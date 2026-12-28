from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx.auth.core import COOKIE, CSRF_HEADER, can, role_in, user_for_token
from bx.db.models import User, Workspace
from bx.db.session import get_db


# Token de API (Authorization: Bearer bxk_...): só leitura do workspace do token, sem dados de contato,
# e, no escopo 'operar', as ferramentas da IA Geral. Aprovar, cofre, modos, pausa, senha: nunca por token.
TOKEN_PREFIXO = "bxk_"
_SEM_CONTATO = {"acesso", "accounts", "conversas", "prospect", "dataset.jsonl", "tokens", "members", "audit", "midia", "exportar.csv"}


def _por_token(request: Request, db: Db, bruto: str) -> User:
    from datetime import datetime, timezone
    from bx.auth.core import audit, token_hash
    from bx.db.models import ApiToken
    agora = datetime.now(timezone.utc)
    t = db.scalar(select(ApiToken).where(ApiToken.token_hash == token_hash(bruto), ApiToken.revoked_at.is_(None),
                                         ApiToken.expires_at > agora))
    u = db.get(User, t.user_id) if t else None
    if t is None or u is None or not u.is_active:
        raise HTTPException(401, "token inválido, vencido ou revogado")
    partes = request.url.path.strip("/").split("/")          # api, w, slug, ...
    ws = db.get(Workspace, t.workspace_id)
    leitura = request.method == "GET" and (partes == ["api", "me"] or (
        len(partes) >= 3 and partes[:2] == ["api", "w"] and not _SEM_CONTATO & set(partes[3:])))
    ferramenta = (request.method == "POST" and t.escopo == "operar" and len(partes) == 6
                  and partes[:2] == ["api", "w"] and partes[3:5] == ["ia-geral", "ferramenta"])
    if not (leitura or ferramenta) or (len(partes) >= 3 and partes[1] == "w" and partes[2] != ws.slug):
        audit(db, u.email, "api_token.negado", workspace_id=t.workspace_id, target=f"{request.method} {request.url.path}"[:200],
              detail={"token": t.prefixo})
        db.commit()
        raise HTTPException(403, "este token não permite esta rota")
    t.last_used_at = agora
    request.state.api_token = t
    return u


def current_user(request: Request, db: Db = Depends(get_db)) -> User:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer ") and auth[7:].strip().startswith(TOKEN_PREFIXO):
        return _por_token(request, db, auth[7:].strip())
    user = user_for_token(db, request.cookies.get(COOKIE))
    if user is None:
        raise HTTPException(401, "não autenticado")
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get(CSRF_HEADER) != "1":
        raise HTTPException(403, "cabeçalho CSRF ausente")
    return user


@dataclass(frozen=True)
class Scope:
    user: User
    ws: Workspace
    role: str
    db: Db


def scoped(perm: str = "read"):
    """Resolve o workspace da rota e exige filiação com a permissão. 404 se não for membro
    (não revela que o workspace existe)."""
    def dep(ws_slug: str, user: User = Depends(current_user), db: Db = Depends(get_db)) -> Scope:
        ws = db.scalar(select(Workspace).where(Workspace.slug == ws_slug))
        role = role_in(user, ws, db) if ws else None
        if ws is None or role is None:
            raise HTTPException(404, "workspace não encontrado")
        if not can(role, perm):
            raise HTTPException(403, f"seu papel ({role}) não permite {perm}")
        return Scope(user, ws, role, db)
    return dep
