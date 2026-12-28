"""IA Geral: conversa do dono com o Opus 5.5, que comanda o sistema pelas ferramentas de bx.ia_geral."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from bx import ia_geral as ia
from bx.api.deps import Scope, scoped
from bx.db.models import IAGeralConversa

router = APIRouter(prefix="/api")


class TurnoIn(BaseModel):
    mensagem: str = Field(min_length=1, max_length=20000)
    conversa_id: uuid.UUID | None = None


def _resumo(c: IAGeralConversa) -> dict:
    return {"id": str(c.id), "titulo": c.titulo, "atualizada_em": c.updated_at.isoformat() if c.updated_at else None}


def _visivel(msgs: list[dict]) -> list[dict]:
    """Só o que o dono precisa ver: textos dele e da IA (sem blocos de raciocínio nem resultados brutos)."""
    out = []
    for m in msgs:
        if isinstance(m.get("content"), str):
            out.append({"de": m["role"], "texto": m["content"]})
            continue
        txt = "\n".join(b.get("text", "") for b in m.get("content") or [] if b.get("type") == "text").strip()
        if txt:
            out.append({"de": m["role"], "texto": txt})
    return out


@router.get("/w/{ws_slug}/ia-geral")
def listar(sc: Scope = Depends(scoped("executor.write"))) -> dict:
    cs = sc.db.scalars(select(IAGeralConversa).where(IAGeralConversa.workspace_id == sc.ws.id, IAGeralConversa.usuario == sc.user.email)
                       .order_by(IAGeralConversa.updated_at.desc()).limit(30))
    from bx import cofre
    return {"conversas": [_resumo(c) for c in cs], "modelo": ia.MODELO,
            "configurada": bool(cofre.get("anthropic_key")) or ia._client_factory is not None}


@router.get("/w/{ws_slug}/ia-geral/{cid}")
def abrir(cid: uuid.UUID, sc: Scope = Depends(scoped("executor.write"))) -> dict:
    c = sc.db.scalar(select(IAGeralConversa).where(IAGeralConversa.id == cid, IAGeralConversa.workspace_id == sc.ws.id,
                                                   IAGeralConversa.usuario == sc.user.email))
    if c is None:
        raise HTTPException(404, "conversa não encontrada")
    return _resumo(c) | {"mensagens": _visivel(c.mensagens), "acoes": c.acoes}


@router.post("/w/{ws_slug}/ia-geral")
def turno(body: TurnoIn, sc: Scope = Depends(scoped("executor.write"))) -> dict:
    c = None
    if body.conversa_id:
        c = sc.db.scalar(select(IAGeralConversa).where(IAGeralConversa.id == body.conversa_id, IAGeralConversa.workspace_id == sc.ws.id,
                                                       IAGeralConversa.usuario == sc.user.email))
        if c is None:
            raise HTTPException(404, "conversa não encontrada")
    try:
        msgs, texto, feitas = ia.conversar(sc.db, sc.ws, sc.user.email, c.mensagens if c else [], body.mensagem)
    except ia.IAIndisponivel as e:
        sc.db.rollback()
        raise HTTPException(503, str(e))
    except Exception as e:  # erro da API: nada do turno fica gravado
        sc.db.rollback()
        raise HTTPException(502, f"IA Geral falhou: {type(e).__name__}")
    if c is None:
        c = IAGeralConversa(workspace_id=sc.ws.id, usuario=sc.user.email, titulo=body.mensagem[:150], mensagens=[], acoes=[])
        sc.db.add(c)
    c.mensagens = msgs
    c.acoes = (c.acoes or []) + feitas
    sc.db.commit()
    return _resumo(c) | {"resposta": texto, "acoes": feitas}
