"""Autenticação local (fatia 1) e RBAC por workspace.

* Senha com Argon2id; sessão opaca (32 bytes aleatórios) em cookie HttpOnly + SameSite=Strict;
  no banco fica só o sha256 do token. Nada de token em URL.
* Mutação exige o cabeçalho `X-BX-CSRF: 1` (formulário de outro site não consegue enviá-lo).
* Autorização sempre no servidor, por workspace: a rota recebe o slug e a filiação é conferida.
* OIDC entra no lugar do login por senha sem mudar sessão nem RBAC (ADR 0004).
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session as Db

from bx.db.models import AuditEvent, Membership, Session, User, Workspace

_ph = PasswordHasher()
COOKIE = "bx_session"
CSRF_HEADER = "x-bx-csrf"

PERMISSIONS: dict[str, frozenset[str]] = {
    "read": frozenset({"admin", "director", "approver", "operator", "analyst", "data_steward", "viewer"}),
    "fronts.write": frozenset({"admin", "director"}),
    "killswitch.write": frozenset({"admin", "director", "operator"}),
    "catalog.approve": frozenset({"admin", "director", "approver"}),
    "plays.run": frozenset({"admin", "director", "operator"}),
    "audit.read": frozenset({"admin", "director"}),
    "ai.read": frozenset({"admin", "director", "data_steward", "analyst"}),
    "ai.act": frozenset({"admin", "director"}),
    "ai.train": frozenset({"admin", "director", "data_steward"}),
    "radar.write": frozenset({"admin", "director", "analyst"}),
    "executor.read": frozenset({"admin", "director", "approver", "operator", "analyst"}),
    "executor.write": frozenset({"admin", "director"}),
    "executor.approve": frozenset({"admin", "director", "approver"}),
    "executor.agentes": frozenset({"admin", "director"}),
    # Aprovar post para publicação é decisão de dono/diretor (regra da fábrica: aprovação explícita).
    "social.approve": frozenset({"admin", "director"}),
    # Leads e conversas têm dado pessoal: só quem trabalha com eles (sem viewer/approver).
    "prospect.read": frozenset({"admin", "director", "operator", "analyst", "data_steward"}),
    "prospect.write": frozenset({"admin", "director", "operator", "analyst"}),
    "scanner.read": frozenset({"admin", "director", "operator", "analyst"}),
    "scanner.write": frozenset({"admin", "director"}),
}


def hash_password(pw: str) -> str:
    if len(pw) < 12:
        raise ValueError("senha precisa de pelo menos 12 caracteres")
    return _ph.hash(pw)


def verify_password(hashed: str | None, pw: str) -> bool:
    if not hashed:
        _ph.hash("timing-equalizer")
        return False
    try:
        return _ph.verify(hashed, pw)
    except (VerificationError, InvalidHashError):
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def audit(db: Db, actor: str, action: str, *, workspace_id=None, target: str | None = None,
          detail: dict | None = None, ip: str | None = None) -> None:
    db.add(AuditEvent(actor=actor, action=action, workspace_id=workspace_id, target=target, detail=detail or {}, ip=ip))


def recent_failures(db: Db, email: str, minutes: int = 15) -> int:
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    return db.scalar(select(func.count()).select_from(AuditEvent).where(
        AuditEvent.action == "auth.login_failed", AuditEvent.actor == email.lower(), AuditEvent.at > since)) or 0


class Throttled(Exception):
    """Excesso de tentativas falhas na janela: o cliente deve esperar (HTTP 429)."""


def login(db: Db, email: str, password: str, hours: int, ip: str | None, max_attempts: int) -> tuple[User, str] | None:
    email = email.strip().lower()
    if recent_failures(db, email) >= max_attempts:
        audit(db, email, "auth.login_throttled", ip=ip)
        raise Throttled()
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not user.is_active or not verify_password(user.password_hash, password):
        audit(db, email, "auth.login_failed", ip=ip)
        return None
    token = secrets.token_urlsafe(32)
    db.add(Session(token_hash=token_hash(token), user_id=user.id, ip=ip,
                   expires_at=datetime.now(timezone.utc) + timedelta(hours=hours)))
    audit(db, email, "auth.login", ip=ip)
    return user, token


def user_for_token(db: Db, token: str | None) -> User | None:
    if not token:
        return None
    now = datetime.now(timezone.utc)
    s = db.scalar(select(Session).where(Session.token_hash == token_hash(token), Session.revoked_at.is_(None),
                                        Session.expires_at > now))
    if s is None:
        return None
    u = db.get(User, s.user_id)
    return u if u and u.is_active else None


MAX_SESSAO_DIAS = 7   # mesmo em uso contínuo, pede a senha de novo depois disso


def renovar(db: Db, token: str | None, hours: int) -> int:
    """Sessão em uso não vence no meio do trabalho: passada metade do prazo, vale mais `hours` a partir de agora, até
    MAX_SESSAO_DIAS desde o login. Devolve os segundos de validade se renovou, 0 se não. Vencida ou revogada não volta."""
    now = datetime.now(timezone.utc)
    s = db.scalar(select(Session).where(Session.token_hash == token_hash(token), Session.revoked_at.is_(None),
                                        Session.expires_at > now)) if token else None
    if s is None or s.expires_at - now > timedelta(hours=hours) / 2:
        return 0
    novo = min(now + timedelta(hours=hours), s.created_at + timedelta(days=MAX_SESSAO_DIAS))
    if novo <= s.expires_at:
        return 0
    s.expires_at = novo
    return int((novo - now).total_seconds())


def logout(db: Db, token: str | None) -> None:
    if token:
        s = db.scalar(select(Session).where(Session.token_hash == token_hash(token)))
        if s and s.revoked_at is None:
            s.revoked_at = datetime.now(timezone.utc)


def change_password(db: Db, user: User, current: str, new: str, keep_token: str | None) -> bool:
    """Troca a senha e revoga todas as outras sessões do usuário (a atual continua válida)."""
    if not verify_password(user.password_hash, current):
        audit(db, user.email, "auth.password_change_failed")
        return False
    user.password_hash = hash_password(new)
    keep = token_hash(keep_token) if keep_token else None
    now = datetime.now(timezone.utc)
    for s in db.scalars(select(Session).where(Session.user_id == user.id, Session.revoked_at.is_(None))):
        if s.token_hash != keep:
            s.revoked_at = now
    audit(db, user.email, "auth.password_changed")
    return True


def reset_admin(db: Db, email: str, codigo: str) -> str | None:
    """Reset de emergência da senha (BX_RESET_ADMIN=<código> no ambiente do app).

    Gera senha aleatória de uso único, revoga todas as sessões do usuário e devolve a senha para o bootstrap escrever
    UMA vez no log do container. Cada código vale uma vez só (guardado como hash na auditoria), para o reinício do app
    com a variável ainda ligada não trocar a senha de novo. Devolve None se o código já foi usado ou o usuário não existe.
    """
    import hashlib
    import secrets

    codigo = (codigo or "").strip()
    if len(codigo) < 6:
        return None
    alvo = "reset:" + hashlib.sha256(codigo.encode()).hexdigest()[:32]
    if db.scalar(select(AuditEvent.id).where(AuditEvent.action == "auth.admin_reset", AuditEvent.target == alvo).limit(1)):
        return None
    user = db.scalar(select(User).where(User.email == email.lower().strip()))
    if user is None:
        return None
    pw = secrets.token_urlsafe(18)
    user.password_hash = hash_password(pw)
    user.is_active = True
    now = datetime.now(timezone.utc)
    for s in db.scalars(select(Session).where(Session.user_id == user.id, Session.revoked_at.is_(None))):
        s.revoked_at = now
    audit(db, "system", "auth.admin_reset", target=alvo, detail={"email": user.email})
    return pw


def role_in(user: User, ws: Workspace, db: Db) -> str | None:
    if user.is_superadmin:
        return "admin"
    return db.scalar(select(Membership.role).where(Membership.user_id == user.id, Membership.workspace_id == ws.id))


def can(role: str | None, perm: str) -> bool:
    return role is not None and role in PERMISSIONS.get(perm, frozenset())
