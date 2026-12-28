"""Cofre: o superadmin grava chaves de integração; a API nunca devolve os valores secretos."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as Db

from bx import cofre
from bx.api.deps import current_user
from bx.auth.core import audit
from bx.db.models import User
from bx.db.session import get_db

router = APIRouter(prefix="/api")


def _super(user: User = Depends(current_user)) -> User:
    if not user.is_superadmin:
        raise HTTPException(403, "só o superadmin mexe no cofre")
    return user


class SegredoIn(BaseModel):
    valor: str | None = Field(default=None, max_length=4000)


@router.get("/cofre")
def listar(user: User = Depends(_super)) -> dict:
    return {"itens": cofre.estado()}


@router.put("/cofre/{nome}")
def definir(nome: str, body: SegredoIn, user: User = Depends(_super), db: Db = Depends(get_db)) -> dict:
    if nome not in cofre.NOMES:
        raise HTTPException(404, "segredo desconhecido")
    v = (body.valor or "").strip() or None
    if v and nome.endswith("_url") and not v.startswith("https://"):
        raise HTTPException(422, "a URL precisa começar com https://")
    cofre.definir(nome, v)
    audit(db, user.email, "cofre.definido" if v else "cofre.apagado", target=nome)   # nunca o valor
    db.commit()
    return {"itens": cofre.estado()}
