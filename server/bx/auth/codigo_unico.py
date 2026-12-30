"""Código de uso único para o admin (BX_ADMIN_EMAIL) definir a própria senha. Aqui fica só o hash; o código tem mais de
130 bits, vale uma vez (o uso fica na auditoria) e vence sozinho. Para emitir outro, troque HASH e VENCE."""
from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx.auth.core import audit, hash_password
from bx.db.models import AuditEvent, Session, User

HASH = "8df95d2b2976e4ecf0ac7c5132838b544303be6f32477d572a8f146e9e6c3f18"
VENCE = "2026-12-30T11:29:00+00:00"


def normalizar(codigo: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (codigo or "").upper())


def definir(db: Db, codigo: str, senha: str, ip: str | None = None) -> User | None:
    """Troca a senha do admin e encerra as sessões antigas. None se o código não confere, já foi usado ou venceu."""
    import hmac
    h = hashlib.sha256(normalizar(codigo).encode()).hexdigest()
    if not hmac.compare_digest(h, HASH) or datetime.now(timezone.utc) > datetime.fromisoformat(VENCE):
        return None
    email = os.environ.get("BX_ADMIN_EMAIL", "").strip().lower()
    user = db.scalar(select(User).where(User.email == email).with_for_update()) if email else None   # trava: dois envios juntos, um só vale
    alvo = "codigo:" + h[:32]
    if user is None or db.scalar(select(AuditEvent.id).where(AuditEvent.action == "auth.senha_por_codigo", AuditEvent.target == alvo).limit(1)):
        return None
    user.password_hash, user.is_active = hash_password(senha), True
    now = datetime.now(timezone.utc)
    for s in db.scalars(select(Session).where(Session.user_id == user.id, Session.revoked_at.is_(None))):
        s.revoked_at = now
    audit(db, user.email, "auth.senha_por_codigo", target=alvo, ip=ip)
    db.flush()
    return user
