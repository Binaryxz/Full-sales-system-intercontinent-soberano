"""Chave de supressão: sha256 da chave normalizada (e-mail em minúsculas, telefone em E.164). Nunca o valor puro."""
from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx.db.models import Suppression


def normalize(key: str) -> str:
    k = (key or "").strip()
    return k.lower() if "@" in k else ("+" + "".join(c for c in k if c.isdigit()) if k else "")


def key_hash(key: str) -> str:
    return hashlib.sha256(normalize(key).encode()).hexdigest()


def suppressed_hashes(db: Db, workspace_id, hashes: set[str]) -> set[str]:
    if not hashes:
        return set()
    return set(db.scalars(select(Suppression.key_hash).where(Suppression.workspace_id == workspace_id,
                                                             Suppression.key_hash.in_(hashes))))
