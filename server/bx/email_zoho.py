"""E-mail pela API do Zoho Mail com as chaves que já estão no cofre (client ID, secret e refresh token).

Regras (falha fechada):
- só sai o que o dono aprovou na fila (ExecAction tipo "email", status "aprovado");
- integração `email`: off → nada; dry_run → nada sai, só registra o que sairia; on → envia;
- kill switch do workspace, do canal ou da integração `email` para tudo;
- lista de supressão é checada antes de cada envio;
- o endereço é resolvido aqui no servidor (o modelo de IA nunca vê o e-mail do contato);
- nenhum segredo em URL nem em log.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx import cofre

_http_factory = None          # testes trocam
_cache: dict = {}
_lock = threading.Lock()


class EmailErro(RuntimeError):
    pass


def _dc() -> str:
    return (cofre.get("zoho_dc") or "com").strip().lstrip(".") or "com"


def _http() -> httpx.Client:
    return _http_factory() if _http_factory else httpx.Client(timeout=20)


def configurado() -> bool:
    return all(cofre.get(n) for n in ("zoho_client_id", "zoho_client_secret", "zoho_refresh_token"))


def _token(http) -> str:
    with _lock:
        if _cache.get("token") and _cache.get("expira", 0) > time.time() + 60:
            return _cache["token"]
    if not configurado():
        raise EmailErro("faltam as chaves da API do Zoho no cofre (client ID, client secret e refresh token)")
    r = http.post(f"https://accounts.zoho.{_dc()}/oauth/v2/token",   # segredos no corpo, nunca na URL
                  data={"refresh_token": cofre.get("zoho_refresh_token"), "client_id": cofre.get("zoho_client_id"),
                        "client_secret": cofre.get("zoho_client_secret"), "grant_type": "refresh_token"})
    j = r.json() if r.content else {}
    if r.status_code != 200 or not j.get("access_token"):
        raise EmailErro(f"o Zoho recusou o refresh token ({j.get('error') or r.status_code})")
    with _lock:
        _cache.update(token=j["access_token"], expira=time.time() + int(j.get("expires_in", 3600)))
    return j["access_token"]


def _conta(http, token: str) -> dict:
    if _cache.get("conta"):
        return _cache["conta"]
    r = http.get(f"https://mail.zoho.{_dc()}/api/accounts", headers={"Authorization": f"Zoho-oauthtoken {token}"})
    if r.status_code != 200:
        raise EmailErro("o token não tem permissão de ler a conta de e-mail (escopo ZohoMail.accounts.READ)")
    dados = (r.json() or {}).get("data") or []
    if not dados:
        raise EmailErro("nenhuma conta de e-mail no Zoho")
    preferida = cofre.get("zoho_conta")
    c = next((d for d in dados if str(d.get("accountId")) == str(preferida)), dados[0])
    conta = {"id": str(c.get("accountId")), "email": c.get("primaryEmailAddress") or c.get("mailboxAddress")}
    _cache["conta"] = conta
    return conta


def verificar() -> dict:
    """Testa a conexão sem enviar nada: troca o refresh token e lê a conta."""
    http = _http()
    try:
        conta = _conta(http, _token(http))
    except EmailErro as e:
        return {"ok": False, "erro": str(e)}
    except httpx.HTTPError as e:
        return {"ok": False, "erro": f"sem conexão com o Zoho ({type(e).__name__})"}
    rem = cofre.get("email_from") or conta["email"]
    return {"ok": True, "remetente": _mascarar(rem)}


def _mascarar(e: str | None) -> str | None:
    if not e or "@" not in e:
        return e
    u, d = e.split("@", 1)
    return f"{u[:2]}•••@{d}"


def enviar(para: str, assunto: str, texto: str) -> dict:
    http = _http()
    token = _token(http)
    conta = _conta(http, token)
    r = http.post(f"https://mail.zoho.{_dc()}/api/accounts/{conta['id']}/messages",
                  headers={"Authorization": f"Zoho-oauthtoken {token}"},
                  json={"fromAddress": cofre.get("email_from") or conta["email"], "toAddress": para,
                        "subject": assunto[:250], "content": texto, "mailFormat": "plaintext"})
    if r.status_code not in (200, 201):
        st = ((r.json() or {}).get("status") or {}) if r.content else {}
        raise EmailErro(f"o Zoho não enviou ({st.get('description') or r.status_code}); o token precisa do escopo ZohoMail.messages.CREATE")
    return {"enviado_em": datetime.now(timezone.utc).isoformat()}


def guardar_na_caixa(assunto: str, texto: str, nome: str, dados: bytes) -> None:
    """Manda um anexo para a PRÓPRIA caixa do Zoho (backup). O destino é sempre a conta conectada, nunca um parâmetro."""
    http = _http()
    token = _token(http)
    conta = _conta(http, token)
    base, h = f"https://mail.zoho.{_dc()}/api/accounts/{conta['id']}/messages", {"Authorization": f"Zoho-oauthtoken {token}"}
    r = http.post(f"{base}/attachments", params={"uploadType": "multipart"}, headers=h, timeout=180,
                  files={"attach": (nome, dados, "application/octet-stream")})
    d = (r.json() or {}).get("data") if r.status_code in (200, 201) and r.content else None
    d = d[0] if isinstance(d, list) and d else d
    if not isinstance(d, dict) or not d.get("storeName"):
        raise EmailErro(f"o Zoho não aceitou o anexo do backup (HTTP {r.status_code})")
    r = http.post(base, headers=h, timeout=60, json={
        "fromAddress": conta["email"], "toAddress": conta["email"], "subject": assunto[:250], "content": texto, "mailFormat": "plaintext",
        "attachments": [{k: d.get(k) for k in ("storeName", "attachmentPath", "attachmentName")}]})
    if r.status_code not in (200, 201):
        raise EmailErro(f"o Zoho não guardou o backup (HTTP {r.status_code})")


def enviar_teste() -> dict:
    """Teste para a própria caixa do Zoho (o dono), nunca para contato."""
    http = _http()
    conta = _conta(http, _token(http))
    para = cofre.get("email_from") or conta["email"]
    enviar(para, "bxsales: teste de e-mail", "Se você recebeu isto, o envio pelo Zoho está funcionando.")
    return {"para": _mascarar(para)}


# ------------------------------------------------------------------ fila (outbox)

def _travado(db: Db, ws) -> str | None:
    from bx.db.models import IntegrationSetting, KillSwitchRow
    m = db.scalar(select(IntegrationSetting.mode).where(IntegrationSetting.workspace_id == ws.id,
                                                        IntegrationSetting.integration == "email")) or "off"
    if m == "off":
        return "integração email desligada"
    for k in db.scalars(select(KillSwitchRow).where(KillSwitchRow.workspace_id == ws.id, KillSwitchRow.released_at.is_(None))):
        if (k.scope, k.value) in (("workspace", ws.slug), ("channel", "email"), ("integration", "email")):
            return f"kill switch ativo ({k.scope}: {k.value})"
    return None if m == "on" else f"modo {m}: nada sai"


def destinatario(db: Db, ws, ref: str | None) -> str | None:
    """destino_ref = 'lead:<uuid>' ou 'pessoa:<uuid>'. Só aqui o endereço é lido."""
    import uuid
    from bx.db.models import Person, ProspectLead
    if not ref or ":" not in ref:
        return None
    tipo, i = ref.split(":", 1)
    try:
        uid = uuid.UUID(i)
    except ValueError:
        return None
    if tipo == "lead":
        x = db.scalar(select(ProspectLead).where(ProspectLead.id == uid, ProspectLead.workspace_id == ws.id))
        return x.email if x and not x.suppressed else None
    if tipo == "pessoa":
        x = db.scalar(select(Person).where(Person.id == uid, Person.workspace_id == ws.id))
        return getattr(x, "email", None) if x else None
    return None


def despachar(db: Db, ws, limite: int = 20) -> dict:
    """Envia os e-mails aprovados. Chamado pelo heartbeat do executor; nunca levanta."""
    from bx.db.models import ExecAction
    from bx.policy.suppression import key_hash, suppressed_hashes
    fila = list(db.scalars(select(ExecAction).where(ExecAction.workspace_id == ws.id, ExecAction.tipo == "email",
                                                    ExecAction.status == "aprovado").order_by(ExecAction.decidido_em).limit(limite)))
    if not fila:
        return {"enviados": 0}
    trava = _travado(db, ws)
    if trava:
        for x in fila:
            if x.resultado.get("trava") != trava:
                x.resultado = {**x.resultado, "trava": trava}
        db.flush()
        return {"enviados": 0, "trava": trava}
    enviados = falhas = 0
    for x in fila:
        para = destinatario(db, ws, x.destino_ref)
        if not para:
            x.status, x.resultado = "falhou", {**x.resultado, "erro": "sem e-mail no cadastro (ou contato suprimido)"}
            falhas += 1
            continue
        if suppressed_hashes(db, ws.id, {key_hash(para)}):
            x.status, x.resultado = "falhou", {**x.resultado, "erro": "contato na lista de supressão"}
            falhas += 1
            continue
        x.status = "em_envio"
        db.flush()
        try:
            r = enviar(para, str(x.conteudo.get("assunto") or "Binary XZ"), str(x.conteudo.get("texto") or ""))
            x.status, x.resultado = "enviado", {**x.resultado, **r, "por": "zoho"}
            enviados += 1
        except Exception as e:   # noqa: BLE001 — falha de um não para a fila
            x.status, x.resultado = "falhou", {**x.resultado, "erro": str(e)[:300]}
            falhas += 1
    db.flush()
    return {"enviados": enviados, "falhas": falhas}
