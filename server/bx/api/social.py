"""Redes sociais: marcas, fila de aprovação, publicados e métricas da fábrica de conteúdo, por workspace."""
from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from bx.api.deps import Scope, scoped
from bx.auth.core import audit
from bx.db.models import ExecAction, IntegrationSetting, KillSwitchRow
from bx.settings import get_settings
from bx.social import instagram as ig
from bx.social.fabrica import ETAPAS, TERMINAIS, Conflito, Fabrica, FabricaIndisponivel

router = APIRouter(prefix="/api")
_fabrica_factory = None  # testes substituem

Status = Literal["pauta", "roteiro", "factcheck", "narracao", "render", "aguardando_aprovacao", "aprovado",
                 "publicado", "bloqueado", "falhou", "rejeitado"]


def fabrica() -> Fabrica | None:
    if _fabrica_factory:
        return _fabrica_factory()
    d = get_settings().fabrica_data
    return Fabrica(Path(d)) if d else None


def _prefixos(ws_slug: str) -> list[str]:
    out = []
    for par in get_settings().social_brands.split(","):
        if "=" in par:
            pref, ws = (x.strip() for x in par.split("=", 1))
            if pref and ws == ws_slug:
                out.append(pref)
    return out


def _marcas_do_ws(fab: Fabrica, ws_slug: str) -> list[dict]:
    pref = _prefixos(ws_slug)
    return [m for m in fab.marcas() if any(m["slug"].startswith(p) for p in pref)]


def modo(sc: Scope, integracao: str = "social") -> str:
    killed = sc.db.scalar(select(KillSwitchRow.id).where(
        KillSwitchRow.workspace_id == sc.ws.id, KillSwitchRow.released_at.is_(None),
        (KillSwitchRow.scope == "workspace") | ((KillSwitchRow.scope == "integration") & (KillSwitchRow.value == integracao))))
    if killed:
        return "off"
    row = sc.db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == sc.ws.id,
                                                       IntegrationSetting.integration == integracao))
    return row.mode if row else "off"


def _fab_ou_503() -> Fabrica:
    fab = fabrica()
    if fab is None or not fab.disponivel():
        raise HTTPException(503, "fábrica de conteúdo não conectada (BX_FABRICA_DATA)")
    return fab


def _post_do_ws(fab: Fabrica, sc: Scope, vid: str) -> dict:
    p = fab.post(vid)
    if p is None or not any(p["marca"].startswith(x) for x in _prefixos(sc.ws.slug)):
        raise HTTPException(404, "post não encontrado")
    return p


@router.get("/w/{ws_slug}/social")
def social(sc: Scope = Depends(scoped())) -> dict:
    fab = fabrica()
    base = {"modo": modo(sc), "etapas": ETAPAS, "terminais": TERMINAIS, "pode_aprovar": sc.role in ("admin", "director")}
    if fab is None or not fab.disponivel():
        return {**base, "disponivel": False, "marcas": [], "aguardando": [], "recentes": [],
                "motivo": "Defina BX_FABRICA_DATA com a pasta de dados da fábrica (fabrica.sqlite)."}
    try:
        marcas = _marcas_do_ws(fab, sc.ws.slug)
        slugs = [m["slug"] for m in marcas]
        cont = fab.contagem(slugs)
        return {**base, "disponivel": True, "kill_switch_fabrica": fab.kill_switch(),
                "marcas": [dict(m, **cont.get(m["slug"], {})) for m in marcas],
                "aguardando": fab.posts(slugs, ["aguardando_aprovacao"], 50),
                "recentes": fab.posts(slugs, ["publicado"], 30)}
    except FabricaIndisponivel as e:
        raise HTTPException(503, str(e))


@router.get("/w/{ws_slug}/social/posts")
def posts(status: list[Status] | None = Query(None), marca: str | None = None, limite: int = Query(100, ge=1, le=500),
          sc: Scope = Depends(scoped())) -> dict:
    fab = _fab_ou_503()
    slugs = [m["slug"] for m in _marcas_do_ws(fab, sc.ws.slug)]
    if marca:
        slugs = [s for s in slugs if s == marca]
    return {"items": fab.posts(slugs, list(status) if status else None, limite)}


@router.get("/w/{ws_slug}/social/posts/{vid}")
def post(vid: str, sc: Scope = Depends(scoped())) -> dict:
    return _post_do_ws(_fab_ou_503(), sc, vid)


@router.get("/w/{ws_slug}/social/posts/{vid}/midia/{tipo}")
def midia(vid: str, tipo: Literal["video", "capa"], sc: Scope = Depends(scoped())) -> FileResponse:
    fab = _fab_ou_503()
    _post_do_ws(fab, sc, vid)
    path = fab.arquivo(vid, "mp4" if tipo == "video" else "capa")
    if path is None:
        raise HTTPException(404, "arquivo não disponível")
    media = {".mp4": "video/mp4", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
    if path.suffix.lower() not in media:
        raise HTTPException(404, "arquivo não disponível")
    return FileResponse(path, media_type=media[path.suffix.lower()], headers={"Cache-Control": "private, max-age=300"})


class Decisao(BaseModel):
    aprovar: bool
    motivo: str | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def _motivo(self):
        if not self.aprovar and not (self.motivo or "").strip():
            raise ValueError("rejeição precisa de motivo")
        return self


@router.post("/w/{ws_slug}/social/posts/{vid}/decisao")
def decidir(vid: str, body: Decisao, sc: Scope = Depends(scoped("social.approve"))) -> dict:
    fab = _fab_ou_503()
    p = _post_do_ws(fab, sc, vid)
    m = modo(sc)
    acao = "social.approve" if body.aprovar else "social.reject"
    detail = {"marca": p["marca"], "tema": p["tema"], "modo": m, "motivo": body.motivo}
    if m == "off":
        raise HTTPException(409, "integração social em off: decisões ficam só na fábrica. Mude para dry_run ou on em Integrações.")
    if m == "dry_run":
        audit(sc.db, sc.user.email, acao + ".dry_run", workspace_id=sc.ws.id, target=vid, detail=detail)
        sc.db.commit()
        return {"id": vid, "status": p["status"], "dry_run": True,
                "mensagem": "Simulação: registrado na auditoria, a fábrica não foi alterada."}
    try:
        r = fab.decidir(vid, f"{sc.user.email} (painel BX)", body.aprovar, (body.motivo or "").strip() or None)
    except Conflito as e:
        raise HTTPException(409, str(e))
    except KeyError:
        raise HTTPException(404, "post não encontrado")
    except FabricaIndisponivel as e:
        raise HTTPException(503, str(e))
    audit(sc.db, sc.user.email, acao, workspace_id=sc.ws.id, target=vid, detail=detail)
    sc.db.commit()
    return {**r, "dry_run": False}


# ------------------------------------------------------------------ posts escritos pelo agente (não dependem da fábrica)

def _post_agente(x: ExecAction) -> dict:
    c, r = x.conteudo or {}, x.resultado or {}
    return {"id": str(x.id), "tem_imagem": ig.imagem(str(x.id)).is_file(), "erro": r.get("erro"), "incerto": bool(r.get("incerto")), "marca": c.get("marca") or (x.destino_ref or "").removeprefix("marca:"), "status": x.status,
            **{k: c.get(k) if isinstance(c.get(k), str) else None for k in ("tema", "gancho", "legenda", "cta")},
            "criado": x.created_at.isoformat(), "decidido_por": x.decidido_por, "motivo": x.motivo,
            "permalink": (x.resultado or {}).get("permalink"), "publicado_em": (x.resultado or {}).get("publicado_em")}


@router.get("/w/{ws_slug}/social/agente")
def posts_do_agente(sc: Scope = Depends(scoped())) -> dict:
    """Fila de posts do agente: para aprovar, prontos para postar e publicados."""
    base = select(ExecAction).where(ExecAction.workspace_id == sc.ws.id, ExecAction.tipo == "post").order_by(ExecAction.created_at.desc())
    pega = lambda *st: [_post_agente(x) for x in sc.db.scalars(base.where(ExecAction.status.in_(st)).limit(100))]
    return {"pode_aprovar": sc.role in ("admin", "director"), "aprovar": pega("aguardando_aprovacao"),
            "prontos": pega("aprovado", "em_envio"), "publicados": pega("enviado")}


def _acao_post(sc: Scope, aid: str, travar: bool = False) -> ExecAction:
    try:
        uid = uuid.UUID(aid)
    except ValueError:
        raise HTTPException(404, "post não encontrado")
    q = select(ExecAction).where(ExecAction.id == uid, ExecAction.workspace_id == sc.ws.id, ExecAction.tipo == "post")
    x = sc.db.scalar(q.with_for_update() if travar else q)
    if x is None:
        raise HTTPException(404, "post não encontrado")
    return x


class PublicadoIn(BaseModel):
    permalink: str | None = Field(None, max_length=500, pattern=r"^https://[^\s<>\"]+$")


@router.post("/w/{ws_slug}/social/agente/{aid}/publicado")
def marcar_publicado(aid: str, body: PublicadoIn, sc: Scope = Depends(scoped("social.approve"))) -> dict:
    """A pessoa postou no app da rede e registra aqui. Só vale para post já aprovado."""
    x = _acao_post(sc, aid)
    if x.status not in ("aprovado", "em_envio"):
        raise HTTPException(409, f"post está {x.status}: só dá para marcar o que foi aprovado")
    x.status = "enviado"
    x.resultado = {**(x.resultado or {}), "permalink": body.permalink, "publicado_em": datetime.now(timezone.utc).isoformat(),
                   "relatado_por": sc.user.email}
    audit(sc.db, sc.user.email, "social.publicado_a_mao", workspace_id=sc.ws.id, target=str(x.id), detail={"permalink": body.permalink})
    sc.db.commit()
    return _post_agente(x)


# ------------------------------------------------------------------ Instagram direto

_publicando = threading.Lock()


def _config_social(sc: Scope) -> IntegrationSetting:
    row = sc.db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == sc.ws.id, IntegrationSetting.integration == "social"))
    if row is None:
        row = IntegrationSetting(workspace_id=sc.ws.id, integration="social", mode="off", config={})
        sc.db.add(row)
        sc.db.flush()
    return row


def _contas(sc: Scope) -> list[dict]:
    row = sc.db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == sc.ws.id, IntegrationSetting.integration == "social"))
    return list(((row.config if row else None) or {}).get("instagram") or [])


def _modo_ig(sc: Scope) -> str:
    ms = {modo(sc), modo(sc, "instagram")}
    return "off" if "off" in ms else "on" if ms == {"on"} else "dry_run"


@router.get("/w/{ws_slug}/social/instagram")
def instagram(sc: Scope = Depends(scoped())) -> dict:
    """Situação da conexão. Contas ainda não ligadas a este workspace só aparecem para o superadmin."""
    s = ig.situacao()
    minhas = _contas(sc)
    ids = {c["id"] for c in minhas}
    return {"modo": _modo_ig(sc), "token": s["token"], "faltam": s["faltam"], "erro": s["erro"], "contas": minhas,
            "para_ligar": [c for c in s["contas"] if c["id"] not in ids] if sc.user.is_superadmin else []}


class ContaIn(BaseModel):
    conta_id: str = Field(pattern=r"^\d{5,25}$")
    ligar: bool = True


@router.post("/w/{ws_slug}/social/instagram/contas")
def ligar_conta(body: ContaIn, sc: Scope = Depends(scoped("fronts.write"))) -> dict:
    if not sc.user.is_superadmin:
        raise HTTPException(403, "só o superadmin liga contas do Instagram a um workspace")
    contas = [c for c in _contas(sc) if c["id"] != body.conta_id]
    if body.ligar:
        c = next((c for c in ig.situacao()["contas"] if c["id"] == body.conta_id), None)
        if c is None:
            raise HTTPException(404, "o token da Meta não alcança esta conta")
        contas.append({"id": c["id"], "usuario": c["usuario"]})
    row = _config_social(sc)
    row.config = {**(row.config or {}), "instagram": contas}
    audit(sc.db, sc.user.email, "social.instagram_conta", workspace_id=sc.ws.id, target=body.conta_id, detail={"ligar": body.ligar})
    sc.db.commit()
    return {"contas": contas}


@router.get("/w/{ws_slug}/social/instagram/{conta_id}/posts")
def desempenho(conta_id: str, sc: Scope = Depends(scoped())) -> dict:
    if conta_id not in {c["id"] for c in _contas(sc)}:
        raise HTTPException(404, "conta não ligada a este workspace")
    try:
        return {"itens": ig.desempenho(conta_id)}
    except ig.ErroInstagram as e:
        raise HTTPException(502, f"Instagram: {e}")


@router.post("/w/{ws_slug}/social/agente/{aid}/imagem")
def por_imagem(aid: str, arquivo: UploadFile = File(...), sc: Scope = Depends(scoped("social.approve"))) -> dict:
    x = _acao_post(sc, aid)
    if x.status not in ("aguardando_aprovacao", "aprovado"):
        raise HTTPException(409, f"post está {x.status}")
    try:
        ig.guardar_imagem(str(x.id), arquivo.file.read(ig.MAX_JPEG + 1))
    except ValueError as e:
        raise HTTPException(422, str(e))
    audit(sc.db, sc.user.email, "social.imagem", workspace_id=sc.ws.id, target=str(x.id))
    sc.db.commit()
    return _post_agente(x)


@router.get("/w/{ws_slug}/social/agente/{aid}/imagem")
def ver_imagem(aid: str, sc: Scope = Depends(scoped())) -> FileResponse:
    p = ig.imagem(str(_acao_post(sc, aid).id))
    if not p.is_file():
        raise HTTPException(404, "sem imagem")
    return FileResponse(p, media_type="image/jpeg")


@router.get("/publico/social/{codigo}.jpg")
def imagem_publica(codigo: str) -> FileResponse:
    """A Meta baixa a imagem por aqui. O código é aleatório e some assim que o envio termina."""
    p = ig.publica(codigo)
    if p is None:
        raise HTTPException(404, "não encontrado")
    return FileResponse(p, media_type="image/jpeg", headers={"X-Robots-Tag": "noindex"})


class PublicarIn(BaseModel):
    conta_id: str
    confirmo: bool
    feito_com_ia: bool = True


@router.post("/w/{ws_slug}/social/agente/{aid}/instagram")
def publicar_instagram(aid: str, body: PublicarIn, sc: Scope = Depends(scoped("social.approve"))) -> dict:
    """Publica um post JÁ aprovado, a pedido de uma pessoa. Se a resposta da Meta se perder, a próxima tentativa
    pergunta à Meta se o post saiu antes de publicar de novo."""
    from bx.aprovacao_whatsapp import URL_APP
    if not body.confirmo:
        raise HTTPException(422, "confirme a publicação")
    conta = next((c for c in _contas(sc) if c["id"] == body.conta_id), None)
    if conta is None:
        raise HTTPException(404, "conta não ligada a este workspace")
    m = _modo_ig(sc)
    if m == "off":
        raise HTTPException(409, "social ou instagram está em off (ou com kill switch). Ligue em Começar o dia > Ligar tudo.")
    if not _publicando.acquire(blocking=False):
        raise HTTPException(409, "outra publicação está em andamento; tente em alguns segundos")
    try:
        x = _acao_post(sc, aid, travar=True)
        r = dict(x.resultado or {})
        retomar = x.status == "em_envio" and r.get("conteiner")
        if x.status != "aprovado" and not retomar:
            raise HTTPException(409, f"post está {x.status}: só publica o que foi aprovado")
        if retomar and r.get("conta_id") != conta["id"]:
            raise HTTPException(409, f"este post já foi enviado para @{r.get('conta')}; confira por essa conta")
        c = x.conteudo or {}
        legenda = "\n\n".join(t.strip() for t in (c.get("legenda"), c.get("cta")) if isinstance(t, str) and t.strip())
        if not ig.imagem(str(x.id)).is_file():
            raise HTTPException(422, "o Instagram exige imagem: gere a arte ou envie uma")
        try:
            ig.conferir_legenda(legenda)
        except ValueError as e:
            raise HTTPException(422, str(e))
        if m != "on":
            audit(sc.db, sc.user.email, "social.instagram.dry_run", workspace_id=sc.ws.id, target=str(x.id), detail={"conta": conta["usuario"]})
            sc.db.commit()
            return {**_post_agente(x), "dry_run": True}

        def gravar(status: str, **res) -> None:
            x.status, x.resultado = status, {**(x.resultado or {}), **res}
            sc.db.commit()
        try:
            if retomar and ig.ja_publicado(r["conteiner"]):
                fim = {"media_id": None, "permalink": None}
            else:
                cid = ig.criar_conteiner(conta["id"], str(x.id), legenda, body.feito_com_ia, URL_APP)
                # gravado antes de publicar: se o servidor cair no meio, dá para perguntar à Meta o que houve
                gravar("em_envio", conteiner=cid, conta=conta["usuario"], conta_id=conta["id"], erro=None, incerto=True)
                fim = ig.publicar_conteiner(conta["id"], cid)
        except ig.ErroInstagram as e:
            incerto = x.status == "em_envio" and e.incerto
            gravar("em_envio" if incerto or (retomar and e.incerto) else "aprovado", erro=str(e), incerto=incerto)
            audit(sc.db, sc.user.email, "social.instagram.falhou", workspace_id=sc.ws.id, target=str(x.id), detail={"erro": str(e), "incerto": incerto})
            sc.db.commit()
            raise HTTPException(502, "a Meta não confirmou. Clique de novo: o sistema confere antes de repetir." if incerto else f"Instagram: {e}")
        gravar("enviado", **fim, publicado_em=datetime.now(timezone.utc).isoformat(), relatado_por=sc.user.email, erro=None, incerto=False)
        audit(sc.db, sc.user.email, "social.instagram.publicado", workspace_id=sc.ws.id, target=str(x.id), detail={"conta": conta["usuario"], "media_id": fim["media_id"]})
        sc.db.commit()
        return {**_post_agente(x), "dry_run": False}
    finally:
        _publicando.release()
