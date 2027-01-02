"""Rotas do backup (só superadmin: o arquivo tem todos os workspaces)."""
from __future__ import annotations

import re
import threading

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session as Db

from bx import backup as bk
from bx import cofre, email_zoho
from bx.api.cofre import _super
from bx.auth.core import audit
from bx.db.models import User
from bx.db.session import factory, get_db

router = APIRouter(prefix="/api")
MAX = 120 * 1024 * 1024
_sincrono = False   # testes


def _fazer() -> None:
    if _sincrono:
        bk.fazer()
        return
    threading.Thread(target=lambda: _quieto(), daemon=True, name="backup-agora").start()


def _quieto() -> None:
    try:
        bk.fazer()
    except bk.BackupErro:
        pass


@router.get("/backup")
def estado(user: User = Depends(_super)) -> dict:
    return bk.estado()


@router.post("/backup")
def agora(user: User = Depends(_super), db: Db = Depends(get_db)) -> dict:
    if bk.estado()["rodando"]:
        raise HTTPException(409, "já existe um backup rodando")
    audit(db, user.email, "backup.feito")
    db.commit()
    _fazer()
    return bk.estado()


@router.post("/backup/ligar-fora")
def ligar_fora(user: User = Depends(_super), db: Db = Depends(get_db)) -> dict:
    """Gera o código (mostrado só aqui, uma vez), liga a cópia criptografada no Zoho e já manda a primeira."""
    if cofre.get("backup_codigo"):
        raise HTTPException(409, "a cópia de fora já está ligada")
    if not email_zoho.configurado():
        raise HTTPException(409, "faltam as chaves do Zoho no cofre")
    codigo = bk.novo_codigo()
    cofre.definir("backup_codigo", codigo)
    audit(db, user.email, "backup.fora_ligado")   # nunca o código
    db.commit()
    _fazer()
    return {**bk.estado(), "codigo": codigo}


@router.get("/backup/baixar")
def baixar(user: User = Depends(_super), db: Db = Depends(get_db)) -> Response:
    codigo, arqs = cofre.get("backup_codigo"), bk.copias()
    if not codigo:
        raise HTTPException(409, "ligue a cópia de fora primeiro: é ela que gera o código do arquivo")
    if not arqs:
        raise HTTPException(404, "ainda não há cópia")
    audit(db, user.email, "backup.baixado", target=arqs[0].name)
    db.commit()
    return Response(bk.cifrar(arqs[0].read_bytes(), codigo), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{arqs[0].stem}.bxb"', "Cache-Control": "no-store"})


def _ordem(nome: str) -> tuple[str, int, int]:
    m = re.search(r"^(.*)\.parte(\d+)de(\d+)", nome)
    return (m.group(1), int(m.group(2)), int(m.group(3))) if m else (nome, 1, 1)


@router.post("/backup/restaurar")
def restaurar(arquivos: list[UploadFile] = File(...), codigo: str = Form(""), confirmo: str = Form(""),
              user: User = Depends(_super), db: Db = Depends(get_db)) -> dict:
    if confirmo.strip().upper() != "RESTAURAR":
        raise HTTPException(422, "escreva RESTAURAR para confirmar: o banco atual será trocado")
    arqs = sorted(arquivos, key=lambda a: _ordem(a.filename or ""))
    ordens = [_ordem(a.filename or "") for a in arqs]
    if len({o[0] for o in ordens}) != 1 or [o[1] for o in ordens] != list(range(1, ordens[0][2] + 1)):
        raise HTTPException(422, f"faltam partes ou há arquivos de dias diferentes (são {ordens[0][2]} partes do mesmo dia)")
    dados = b""
    for a in arqs:
        dados += a.file.read(MAX + 1 - len(dados))
        if len(dados) > MAX:
            raise HTTPException(413, "arquivo grande demais")
    email = user.email
    db.commit()   # solta as travas desta requisição: o banco inteiro vai ser trocado
    try:
        r = bk.restaurar(dados, codigo)
    except bk.BackupErro as e:
        raise HTTPException(422, str(e))
    with factory()() as db:
        audit(db, email, "backup.restaurado", detail={"copia_anterior": r["copia_anterior"]})
        db.commit()
    return r
