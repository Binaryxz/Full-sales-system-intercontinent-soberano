"""Rota da importação única (só superadmin: mexe no cofre e em mais de um workspace)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx import importar_tudo as it
from bx.api.cofre import _super
from bx.api.deps import can, role_in
from bx.db.models import User, Workspace
from bx.db.session import get_db

router = APIRouter(prefix="/api")
MAX = 60 * 1024 * 1024
_sincrono = False   # testes


@router.get("/importar-tudo")
def estado(user: User = Depends(_super)) -> dict:
    return it.estado()


@router.post("/importar-tudo")
def importar(arquivo: UploadFile = File(...), user: User = Depends(_super), db: Db = Depends(get_db)) -> dict:
    dados = arquivo.file.read(MAX + 1)
    if len(dados) > MAX:
        raise HTTPException(413, "arquivo grande demais")
    try:
        arqs = it.abrir(dados)
    except Exception:
        raise HTTPException(422, "não é o arquivo de importação (.zip) da operação")
    slugs = [w.slug for w in db.scalars(select(Workspace)) if (r := role_in(user, w, db)) and can(r, "fronts.write")]
    if not it.iniciar(arqs, user.email, slugs, _sincrono):
        raise HTTPException(409, "já existe uma importação rodando")
    return it.estado()
