from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx.auth.core import COOKIE, CSRF_HEADER, can, role_in, user_for_token
from bx.db.models import User, Workspace
from bx.db.session import get_db


def current_user(request: Request, db: Db = Depends(get_db)) -> User:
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
