"""Tokens de agente (sessão Claude, agente legado): `bxa_…`, mostrado uma vez, guardado só o hash.

Valem para um workspace e só para as rotas do executor. Permissões possíveis:
- executor.read: ler o pacote de análise, planos, metas, aprendizados;
- executor.propose: propor plano novo e aprendizado (a decisão é humana, salvo autonomia "aplicar");
- executor.report: relatar métrica do legado, pegar ação aprovada da outbox e dizer o resultado, concluir tarefa Opus.
"""
from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx.db.models import AgentToken, Workspace

PERMS = ("executor.read", "executor.propose", "executor.report")
PREFIXO = "bxa_"


def _hash(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def criar(db: Db, ws: Workspace, nome: str, perms: list[str], por: str, dias: int = 90) -> tuple[AgentToken, str]:
    ruins = set(perms) - set(PERMS)
    if ruins or not perms:
        raise ValueError(f"permissões válidas: {', '.join(PERMS)}")
    if not 1 <= dias <= 365:
        raise ValueError("validade entre 1 e 365 dias")
    bruto = PREFIXO + secrets.token_urlsafe(32)
    row = AgentToken(workspace_id=ws.id, nome=nome[:80], token_hash=_hash(bruto), perms=sorted(set(perms)), created_by=por,
                     expires_at=datetime.now(timezone.utc) + timedelta(days=dias))
    db.add(row)
    db.flush()
    return row, bruto


@dataclass(frozen=True)
class Agente:
    """Principal de máquina: tem e-mail de auditoria, não tem papel humano."""
    id: str
    email: str
    name: str
    perms: tuple[str, ...]


def resolver(db: Db, bruto: str) -> tuple[AgentToken, Agente] | None:
    if not bruto.startswith(PREFIXO):
        return None
    row = db.scalar(select(AgentToken).where(AgentToken.token_hash == _hash(bruto)))
    agora = datetime.now(timezone.utc)
    if row is None or row.revoked_at is not None or row.expires_at <= agora:
        return None
    row.last_used_at = agora
    return row, Agente(str(row.id), f"agente:{row.nome}", row.nome, tuple(row.perms))
