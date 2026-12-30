"""Instagram pela Graph API: contas, publicação de imagem e desempenho.

Publicar tem 3 passos: criar o contêiner (a Meta baixa a imagem de um link público), esperar ficar FINISHED e publicar.
O link público usa um código aleatório e só existe durante o envio. O token vai no cabeçalho, nunca em URL ou log."""
from __future__ import annotations

import os
import re
import secrets
import time
from pathlib import Path

import httpx

from bx import cofre

GRAPH = "https://graph.facebook.com/v25.0"
PERMISSOES = ("instagram_basic", "instagram_content_publish", "instagram_manage_insights", "pages_show_list", "pages_read_engagement")
MAX_JPEG = 8 * 1024 * 1024
_http_factory = None        # testes substituem
_espera = time.sleep        # testes substituem


class ErroInstagram(RuntimeError):
    """`incerto`: a Meta pode ter publicado (a resposta do último passo se perdeu)."""
    def __init__(self, msg: str, incerto: bool = False):
        super().__init__(msg)
        self.incerto = incerto


def _token() -> str | None:
    return cofre.get("meta_ads_token") or cofre.get("meta_token")


def _pedir(metodo: str, rota: str, **kw) -> dict:
    tok = _token()
    if not tok:
        raise ErroInstagram("falta o token da Meta no cofre")
    http = _http_factory() if _http_factory else httpx.Client(timeout=25)
    try:
        with http as c:
            r = c.request(metodo, GRAPH + rota, headers={"Authorization": f"Bearer {tok}"}, **kw)
        d = r.json() if r.content else {}
    except (httpx.HTTPError, ValueError) as e:
        raise ErroInstagram(f"a Meta não respondeu ({type(e).__name__})", incerto=True)
    if r.status_code >= 400 or "error" in d:
        e = d.get("error") or {}
        raise ErroInstagram(str(e.get("error_user_msg") or e.get("message") or f"erro {r.status_code}")[:300].replace(tok, "•••"),
                            incerto=r.status_code >= 500)
    return d


def situacao() -> dict:
    """Permissões que faltam e contas que o token alcança."""
    if not _token():
        return {"token": False, "faltam": list(PERMISSOES), "contas": [], "erro": None}
    try:
        tem = {p["permission"] for p in _pedir("GET", "/me/permissions").get("data", []) if p.get("status") == "granted"}
        faltam = [p for p in PERMISSOES if p not in tem]
        contas = []
        if "pages_show_list" in tem and "instagram_basic" in tem:
            d = _pedir("GET", "/me/accounts", params={"fields": "name,instagram_business_account{id,username,followers_count}", "limit": 100})
            for p in d.get("data", []):
                ig = p.get("instagram_business_account")
                if ig:
                    contas.append({"id": str(ig["id"]), "usuario": ig.get("username"), "seguidores": ig.get("followers_count"), "pagina": p.get("name")})
        return {"token": True, "faltam": faltam, "contas": contas, "erro": None}
    except ErroInstagram as e:
        return {"token": True, "faltam": [], "contas": [], "erro": str(e)}


# ------------------------------------------------------------------ imagens

def pasta() -> Path:
    p = os.environ.get("BX_SOCIAL_DIR") or ("/app/bxdata/social" if Path("/app/bxdata").is_dir()
                                            else str(Path(os.environ.get("TMPDIR", "/tmp")) / "bx_social"))
    return Path(p)


def imagem(post_id: str) -> Path:
    return pasta() / f"{post_id}.jpg"


def guardar_imagem(post_id: str, dados: bytes) -> None:
    if not dados.startswith(b"\xff\xd8\xff"):
        raise ValueError("a imagem precisa ser JPEG")
    if len(dados) > MAX_JPEG:
        raise ValueError("imagem acima de 8 MB")
    p = imagem(post_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_bytes(dados)
    tmp.replace(p)


def publica(codigo: str) -> Path | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", codigo or ""):
        return None
    p = pasta() / "publica" / f"{codigo}.jpg"
    return p if p.is_file() else None


# ------------------------------------------------------------------ publicar

def conferir_legenda(t: str) -> None:
    if len(t) > 2200:
        raise ValueError(f"legenda com {len(t)} caracteres; o Instagram aceita 2.200")
    if len(re.findall(r"#\w+", t)) > 30:
        raise ValueError("mais de 30 hashtags; o Instagram recusa")


def _situacao_conteiner(cid: str) -> str:
    return str(_pedir("GET", f"/{cid}", params={"fields": "status_code"}).get("status_code") or "")


def criar_conteiner(conta: str, post_id: str, legenda: str, ia: bool, url_app: str) -> str:
    cod = secrets.token_urlsafe(32)
    pub = pasta() / "publica" / f"{cod}.jpg"
    pub.parent.mkdir(parents=True, exist_ok=True)
    pub.write_bytes(imagem(post_id).read_bytes())
    try:
        dados = {"image_url": f"{url_app.rstrip('/')}/api/publico/social/{cod}.jpg", "caption": legenda}
        if ia:
            dados["is_ai_generated"] = "true"
        cid = str(_pedir("POST", f"/{conta}/media", data=dados)["id"])
        for _ in range(12):
            st = _situacao_conteiner(cid)
            if st == "FINISHED":
                return cid
            if st in ("ERROR", "EXPIRED"):
                raise ErroInstagram("a Meta não aceitou a imagem")
            _espera(2)
        raise ErroInstagram("a Meta demorou para processar a imagem; tente de novo")
    finally:
        pub.unlink(missing_ok=True)


def publicar_conteiner(conta: str, cid: str) -> dict:
    mid = str(_pedir("POST", f"/{conta}/media_publish", data={"creation_id": cid})["id"])
    try:
        link = _pedir("GET", f"/{mid}", params={"fields": "permalink"}).get("permalink")
    except ErroInstagram:
        link = None         # publicado; só o link não veio
    return {"media_id": mid, "permalink": link}


def ja_publicado(cid: str) -> bool:
    return _situacao_conteiner(cid) == "PUBLISHED"


def desempenho(conta: str, limite: int = 12) -> list[dict]:
    campos = "id,caption,permalink,timestamp,media_type,like_count,comments_count"
    try:
        d = _pedir("GET", f"/{conta}/media", params={"fields": campos + ",insights.metric(reach,saved,shares,views)", "limit": limite})
    except ErroInstagram:   # tipo de mídia sem alguma métrica derruba o pedido inteiro: traz ao menos o básico
        d = _pedir("GET", f"/{conta}/media", params={"fields": campos, "limit": limite})
    out = []
    for m in d.get("data", []):
        ins = {i["name"]: (i.get("values") or [{}])[0].get("value") for i in (m.get("insights") or {}).get("data", [])}
        out.append({"id": m["id"], "legenda": (m.get("caption") or "")[:140], "permalink": m.get("permalink"), "em": m.get("timestamp"),
                    "tipo": m.get("media_type"), "curtidas": m.get("like_count"), "comentarios": m.get("comments_count"),
                    "alcance": ins.get("reach"), "salvos": ins.get("saved"), "compart": ins.get("shares"), "views": ins.get("views")})
    return out
