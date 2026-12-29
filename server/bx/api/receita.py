"""Base de CNPJ direto da Receita: botão na Prospecção, ação do agente (IA Geral) e progresso.

O estado só tem contagens e nomes de arquivo (nenhum dado de contato), então a IA pode ler."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from bx.api.deps import Scope, scoped
from bx.auth.core import audit
from bx.prospect import receita

router = APIRouter(prefix="/api", tags=["receita"])


@router.get("/w/{ws_slug}/receita/estado")
def estado(sc: Scope = Depends(scoped())) -> dict:
    e = receita.estado()
    if e.get("workspace") not in (None, sc.ws.slug):
        return {"rodando": e.get("rodando"), "outro_workspace": True}
    return {k: v for k, v in e.items() if k != "por"} | {"pipeline": receita.rotina_estado(), "automatico": sc.ws.slug in receita.workspaces_auto()}


class BaixarIn(BaseModel):
    mes: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    verticais: list[str] | None = None
    limite: int = Field(default=receita.LIMITE_POR_SETOR, ge=50, le=20000)


@router.post("/w/{ws_slug}/receita/baixar")
def baixar(body: BaixarIn, sc: Scope = Depends(scoped("fronts.write"))) -> dict:
    if sc.ws.is_demo:
        raise HTTPException(409, "workspace demo não importa base real")
    try:
        r = receita.iniciar(sc.ws.slug, sc.user.email, body.mes, body.verticais, body.limite)
    except RuntimeError as ex:
        raise HTTPException(409, str(ex)) from ex
    audit(sc.db, sc.user.email, "prospect.receita", workspace_id=sc.ws.id, detail={"mes": body.mes, "verticais": body.verticais})
    sc.db.commit()
    return {k: v for k, v in r.items() if k != "por"}
