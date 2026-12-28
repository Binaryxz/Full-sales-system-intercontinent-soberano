"""IA Geral: chat do dono com o Opus 5.5, que comanda o sistema pelas ferramentas de bx.ia_geral.

Além do texto, cada turno pode trazer gráficos e propostas (cartões com Aprovar/Recusar) e aceitar anexos.
Propostas só executam quando o dono aprova aqui; a decisão volta para a IA como aviso no turno seguinte.
"""
from __future__ import annotations

import uuid

import json
import queue
import threading
from types import SimpleNamespace

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from bx import ia_geral as ia
from bx.api.deps import Scope, scoped
from bx.auth.core import audit
from bx.db.models import IAGeralConversa

router = APIRouter(prefix="/api")
MAX_ANEXOS = 8


class TurnoIn(BaseModel):
    mensagem: str = Field(min_length=1, max_length=20000)
    conversa_id: uuid.UUID | None = None


class DecisaoIn(BaseModel):
    decisao: str = Field(pattern="^(aprovar|recusar)$")


def _resumo(c: IAGeralConversa) -> dict:
    return {"id": str(c.id), "titulo": c.titulo, "atualizada_em": c.updated_at.isoformat() if c.updated_at else None}


def _e_do_dono(m: dict) -> bool:
    if m.get("role") != "user":
        return False
    if isinstance(m.get("content"), str):
        return True
    return any(b.get("type") in ("document", "image") or (b.get("type") == "text" and not b.get("text", "").startswith(ia.NOTA))
               for b in m.get("content") or [])


def _visivel(msgs: list[dict]) -> list[dict]:
    """Só o que o dono vê: textos dele (com nomes dos anexos) e da IA, numerados por turno."""
    out, turno = [], 0
    for m in msgs:
        if _e_do_dono(m):
            turno += 1
        if isinstance(m.get("content"), str):
            out.append({"de": m["role"], "texto": m["content"], "turno": turno})
            continue
        blocos = m.get("content") or []
        txt = "\n".join(b.get("text", "") for b in blocos if b.get("type") == "text" and not b.get("text", "").startswith(ia.NOTA)).strip()
        anexos = [b.get("title") or "imagem" for b in blocos if b.get("type") in ("document", "image")]
        if txt or anexos:
            out.append({"de": m["role"], "texto": txt, "turno": turno, "anexos": anexos})
    # junta textos seguidos da IA no mesmo turno (o loop de ferramentas fatia a resposta)
    junto: list[dict] = []
    for m in out:
        if junto and m["de"] == "assistant" and junto[-1]["de"] == "assistant" and junto[-1]["turno"] == m["turno"]:
            junto[-1]["texto"] = (junto[-1]["texto"] + "\n\n" + m["texto"]).strip()
        else:
            junto.append(m)
    return junto


def _anexos_publicos(c: IAGeralConversa) -> list[dict]:
    return [{k: v for k, v in a.items() if k != "pacote"} | {"pacote": bool(a.get("pacote"))} for a in (c.anexos or [])]


def _conversa(sc: Scope, cid) -> IAGeralConversa:
    c = sc.db.scalar(select(IAGeralConversa).where(IAGeralConversa.id == cid, IAGeralConversa.workspace_id == sc.ws.id,
                                                   IAGeralConversa.usuario == sc.user.email))
    if c is None:
        raise HTTPException(404, "conversa não encontrada")
    return c


@router.get("/w/{ws_slug}/ia-geral")
def listar(sc: Scope = Depends(scoped("executor.write"))) -> dict:
    cs = sc.db.scalars(select(IAGeralConversa).where(IAGeralConversa.workspace_id == sc.ws.id, IAGeralConversa.usuario == sc.user.email)
                       .order_by(IAGeralConversa.updated_at.desc()).limit(30))
    from bx import cofre
    return {"conversas": [_resumo(c) for c in cs], "modelo": ia.MODELO,
            "configurada": bool(cofre.get("anthropic_key")) or ia._client_factory is not None}


@router.get("/w/{ws_slug}/ia-geral/{cid}")
def abrir(cid: uuid.UUID, sc: Scope = Depends(scoped("executor.write"))) -> dict:
    c = _conversa(sc, cid)
    return _resumo(c) | {"mensagens": _visivel(c.mensagens), "acoes": c.acoes, "artefatos": c.artefatos or [],
                         "anexos": _anexos_publicos(c)}


def _turno(sc, mensagem: str, conversa_id, arquivos: list[tuple[str, bytes]], emit=None) -> dict:
    c = _conversa(sc, conversa_id) if conversa_id else None
    blocos, metas = [], []
    for nome, dados in arquivos[:MAX_ANEXOS]:
        try:
            b, m = ia.ler_anexo(nome, dados)
        except Exception as e:
            raise HTTPException(422, f"anexo: {e}")
        blocos.append(b)
        metas.append(m)
    historico = c.mensagens if c else []
    anexos_conv = (c.anexos if c else []) + metas
    arts_antigos = list(c.artefatos or []) if c else []
    notas = []
    for a in arts_antigos:
        if a.get("tipo") == "aprovacao" and a.get("status") != "pendente" and not a.get("informado"):
            notas.append(f"o dono {'aprovou' if a['status'] in ('aprovada', 'falhou') else 'recusou'} a proposta {a['acao']} "
                         f"({a['id']}); status {a['status']}; resultado: {str(a.get('resultado') or a.get('erro') or '')[:600]}")
            a["informado"] = True
    turno_n = sum(1 for m in historico if _e_do_dono(m)) + 1
    t = ia.Turno(anexos=anexos_conv)
    try:
        msgs, texto, feitas = ia.conversar(sc.db, sc.ws, sc.user.email, historico, mensagem, sc.role, t, blocos, notas, emit)
    except ia.IAIndisponivel as e:
        sc.db.rollback()
        raise HTTPException(503, str(e))
    except Exception as e:  # erro da API: nada do turno fica gravado
        sc.db.rollback()
        raise HTTPException(502, f"IA Geral falhou: {type(e).__name__}")
    for a in t.artefatos + feitas:
        a["turno"] = turno_n
    if c is None:
        c = IAGeralConversa(workspace_id=sc.ws.id, usuario=sc.user.email, titulo=mensagem[:150], mensagens=[], acoes=[], artefatos=[], anexos=[])
        sc.db.add(c)
    c.mensagens = msgs
    c.acoes = (c.acoes or []) + feitas
    c.artefatos = arts_antigos + t.artefatos
    c.anexos = anexos_conv
    sc.db.commit()
    return _resumo(c) | {"resposta": texto, "acoes": feitas, "artefatos": t.artefatos, "turno": turno_n,
                         "anexos": [m["nome"] for m in metas]}


@router.post("/w/{ws_slug}/ia-geral")
def turno(body: TurnoIn, sc: Scope = Depends(scoped("executor.write"))) -> dict:
    return _turno(sc, body.mensagem, body.conversa_id, [])


@router.post("/w/{ws_slug}/ia-geral/com-anexos")
def turno_com_anexos(mensagem: str = Form(..., min_length=1, max_length=20000), conversa_id: str | None = Form(None),
                     arquivos: list[UploadFile] = File(default=[]), sc: Scope = Depends(scoped("executor.write"))) -> dict:
    return _turno(sc, mensagem, uuid.UUID(conversa_id) if conversa_id else None, _ler(arquivos))


def _ler(arquivos: list[UploadFile]) -> list[tuple[str, bytes]]:
    lidos = []
    for f in arquivos[:MAX_ANEXOS]:
        dados = f.file.read(25_000_001)
        if len(dados) > 25_000_000:
            raise HTTPException(413, f"{f.filename}: acima de 25 MB")
        lidos.append((f.filename or "anexo", dados))
    return lidos


def _sse(ev: dict) -> str:
    return f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"


@router.post("/w/{ws_slug}/ia-geral/stream")
def turno_stream(mensagem: str = Form(..., min_length=1, max_length=20000), conversa_id: str | None = Form(None),
                 arquivos: list[UploadFile] = File(default=[]), sc: Scope = Depends(scoped("executor.write"))) -> StreamingResponse:
    """Mesmo turno, em SSE: texto aos pedaços, ferramentas e cartões assim que saem, e o resultado final.
    Roda numa thread com sessão de banco própria (a da requisição fecha antes do streaming)."""
    lidos = _ler(arquivos)
    cid = uuid.UUID(conversa_id) if conversa_id else None
    if cid:
        _conversa(sc, cid)   # 404 antes de abrir o stream
    ws_id, email, role = sc.ws.id, sc.user.email, sc.role
    fila: queue.Queue = queue.Queue()
    FIM = object()

    def trabalhar() -> None:
        from bx.db.models import Workspace
        from bx.db.session import factory
        try:
            with factory()() as db:
                ctx = SimpleNamespace(db=db, ws=db.get(Workspace, ws_id), user=SimpleNamespace(email=email), role=role)
                fila.put({"t": "fim", **_turno(ctx, mensagem, cid, lidos, fila.put)})
        except HTTPException as e:
            fila.put({"t": "erro", "status": e.status_code, "detalhe": str(e.detail)})
        except Exception as e:   # nunca vaza detalhe interno
            fila.put({"t": "erro", "status": 500, "detalhe": f"IA Geral falhou: {type(e).__name__}"})
        finally:
            fila.put(FIM)

    threading.Thread(target=trabalhar, daemon=True, name="ia-geral-turno").start()

    def eventos():
        yield ": ok\n\n"
        while True:
            try:
                ev = fila.get(timeout=15)
            except queue.Empty:
                yield ": ping\n\n"   # mantém o proxy vivo em turnos longos
                continue
            if ev is FIM:
                return
            yield _sse(ev)

    return StreamingResponse(eventos(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


@router.post("/w/{ws_slug}/ia-geral/{cid}/aprovacoes/{aid}")
def decidir(cid: uuid.UUID, aid: str, body: DecisaoIn, sc: Scope = Depends(scoped("executor.write"))) -> dict:
    c = _conversa(sc, cid)
    arts = [dict(a) for a in (c.artefatos or [])]
    art = next((a for a in arts if a.get("id") == aid and a.get("tipo") == "aprovacao"), None)
    if art is None:
        raise HTTPException(404, "proposta não encontrada")
    if art["status"] != "pendente":
        raise HTTPException(409, f"proposta já está {art['status']}")
    if body.decisao == "recusar":
        art["status"] = "recusada"
    else:
        try:
            art["resultado"] = ia.aprovar(sc.db, sc.ws, sc.user.email, sc.role, art, c.anexos or [])
            art["status"] = "aprovada"
        except Exception as e:   # nada fica pela metade: desfaz o que a ação tocou
            sc.db.rollback()
            c = _conversa(sc, cid)
            arts = [dict(a) for a in (c.artefatos or [])]
            art = next(a for a in arts if a.get("id") == aid)
            art["status"], art["erro"] = "falhou", str(e)[:500]
    art["decidido_por"] = sc.user.email
    audit(sc.db, sc.user.email, "ia_geral.decisao", workspace_id=sc.ws.id, target=art["acao"], detail={"status": art["status"]})
    c.artefatos = arts
    sc.db.commit()
    return {"artefato": art}
