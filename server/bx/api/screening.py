from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, HTTPException

from bx import screening as scr
from bx.api.deps import Scope, scoped
from bx.auth.core import audit

router = APIRouter(prefix="/api")
_sincrono = False   # testes: roda na hora


@router.get("/w/{ws_slug}/screening")
def ver(sc: Scope = Depends(scoped("scanner.read"))) -> dict:
    return {"canais": scr.listar(sc.db, sc.ws), "rodando": scr._lock.locked()}


@router.get("/w/{ws_slug}/screening/vertical/{code}")
def da_vertical(code: str, sc: Scope = Depends(scoped("scanner.read"))) -> dict:
    return {"campanhas": scr.campanhas_da_vertical(sc.db, sc.ws, code)}


@router.post("/w/{ws_slug}/screening/rodar")
def rodar(canal: str | None = None, sc: Scope = Depends(scoped("scanner.write"))) -> dict:
    if canal and canal not in scr.CANAIS:
        raise HTTPException(404, "canal desconhecido")
    if scr._lock.locked():
        raise HTTPException(409, "já existe um screening em andamento")
    actor = sc.user.email
    audit(sc.db, actor, "screening.rodar", workspace_id=sc.ws.id, detail={"canal": canal})
    sc.db.commit()

    def job():
        from bx.db.session import factory
        with factory()() as db:
            try:
                scr.rodar(db, actor, so=canal)
            except RuntimeError:
                pass
    if _sincrono:
        job()
    else:
        threading.Thread(target=job, daemon=True).start()
    return {"iniciado": True}
