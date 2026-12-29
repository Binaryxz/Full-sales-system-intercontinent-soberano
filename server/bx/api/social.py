"""Redes sociais: marcas, fila de aprovação, publicados e métricas da fábrica de conteúdo, por workspace."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from bx.api.deps import Scope, scoped
from bx.auth.core import audit
from bx.db.models import ExecAction, IntegrationSetting, KillSwitchRow
from bx.settings import get_settings
from bx.social.fabrica import ETAPAS, TERMINAIS, Conflito, Fabrica, FabricaIndisponivel

router = APIRouter(prefix="/api")
_fabrica_factory = None  # testes substituem

Status = Literal["pauta", "roteiro", "factcheck", "narracao", "render", "aguardando_aprovacao", "aprovado",
                 "publicado", "bloqueado", "falhou", "rejeitado"]


def fabrica() -> Fabrica | None:
    if _fabrica_factory:
        return _fabrica_factory()
    d = get_settings().fabrica_data
    return Fabrica(Path(d)) if d else None


def _prefixos(ws_slug: str) -> list[str]:
    out = []
    for par in get_settings().social_brands.split(","):
        if "=" in par:
            pref, ws = (x.strip() for x in par.split("=", 1))
            if pref and ws == ws_slug:
                out.append(pref)
    return out


def _marcas_do_ws(fab: Fabrica, ws_slug: str) -> list[dict]:
    pref = _prefixos(ws_slug)
    return [m for m in fab.marcas() if any(m["slug"].startswith(p) for p in pref)]


def modo(sc: Scope) -> str:
    killed = sc.db.scalar(select(KillSwitchRow.id).where(
        KillSwitchRow.workspace_id == sc.ws.id, KillSwitchRow.released_at.is_(None),
        (KillSwitchRow.scope == "workspace") | ((KillSwitchRow.scope == "integration") & (KillSwitchRow.value == "social"))))
    if killed:
        return "off"
    row = sc.db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == sc.ws.id,
                                                       IntegrationSetting.integration == "social"))
    return row.mode if row else "off"


def _fab_ou_503() -> Fabrica:
    fab = fabrica()
    if fab is None or not fab.disponivel():
        raise HTTPException(503, "fábrica de conteúdo não conectada (BX_FABRICA_DATA)")
    return fab


def _post_do_ws(fab: Fabrica, sc: Scope, vid: str) -> dict:
    p = fab.post(vid)
    if p is None or not any(p["marca"].startswith(x) for x in _prefixos(sc.ws.slug)):
        raise HTTPException(404, "post não encontrado")
    return p


@router.get("/w/{ws_slug}/social")
def social(sc: Scope = Depends(scoped())) -> dict:
    fab = fabrica()
    base = {"modo": modo(sc), "etapas": ETAPAS, "terminais": TERMINAIS, "pode_aprovar": sc.role in ("admin", "director")}
    if fab is None or not fab.disponivel():
        return {**base, "disponivel": False, "marcas": [], "aguardando": [], "recentes": [],
                "motivo": "Defina BX_FABRICA_DATA com a pasta de dados da fábrica (fabrica.sqlite)."}
    try:
        marcas = _marcas_do_ws(fab, sc.ws.slug)
        slugs = [m["slug"] for m in marcas]
        cont = fab.contagem(slugs)
        return {**base, "disponivel": True, "kill_switch_fabrica": fab.kill_switch(),
                "marcas": [dict(m, **cont.get(m["slug"], {})) for m in marcas],
                "aguardando": fab.posts(slugs, ["aguardando_aprovacao"], 50),
                "recentes": fab.posts(slugs, ["publicado"], 30)}
    except FabricaIndisponivel as e:
        raise HTTPException(503, str(e))


@router.get("/w/{ws_slug}/social/posts")
def posts(status: list[Status] | None = Query(None), marca: str | None = None, limite: int = Query(100, ge=1, le=500),
          sc: Scope = Depends(scoped())) -> dict:
    fab = _fab_ou_503()
    slugs = [m["slug"] for m in _marcas_do_ws(fab, sc.ws.slug)]
    if marca:
        slugs = [s for s in slugs if s == marca]
    return {"items": fab.posts(slugs, list(status) if status else None, limite)}


@router.get("/w/{ws_slug}/social/posts/{vid}")
def post(vid: str, sc: Scope = Depends(scoped())) -> dict:
    return _post_do_ws(_fab_ou_503(), sc, vid)


@router.get("/w/{ws_slug}/social/posts/{vid}/midia/{tipo}")
def midia(vid: str, tipo: Literal["video", "capa"], sc: Scope = Depends(scoped())) -> FileResponse:
    fab = _fab_ou_503()
    _post_do_ws(fab, sc, vid)
    path = fab.arquivo(vid, "mp4" if tipo == "video" else "capa")
    if path is None:
        raise HTTPException(404, "arquivo não disponível")
    media = {".mp4": "video/mp4", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
    if path.suffix.lower() not in media:
        raise HTTPException(404, "arquivo não disponível")
    return FileResponse(path, media_type=media[path.suffix.lower()], headers={"Cache-Control": "private, max-age=300"})


class Decisao(BaseModel):
    aprovar: bool
    motivo: str | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def _motivo(self):
        if not self.aprovar and not (self.motivo or "").strip():
            raise ValueError("rejeição precisa de motivo")
        return self


@router.post("/w/{ws_slug}/social/posts/{vid}/decisao")
def decidir(vid: str, body: Decisao, sc: Scope = Depends(scoped("social.approve"))) -> dict:
    fab = _fab_ou_503()
    p = _post_do_ws(fab, sc, vid)
    m = modo(sc)
    acao = "social.approve" if body.aprovar else "social.reject"
    detail = {"marca": p["marca"], "tema": p["tema"], "modo": m, "motivo": body.motivo}
    if m == "off":
        raise HTTPException(409, "integração social em off: decisões ficam só na fábrica. Mude para dry_run ou on em Integrações.")
    if m == "dry_run":
        audit(sc.db, sc.user.email, acao + ".dry_run", workspace_id=sc.ws.id, target=vid, detail=detail)
        sc.db.commit()
        return {"id": vid, "status": p["status"], "dry_run": True,
                "mensagem": "Simulação: registrado na auditoria, a fábrica não foi alterada."}
    try:
        r = fab.decidir(vid, f"{sc.user.email} (painel BX)", body.aprovar, (body.motivo or "").strip() or None)
    except Conflito as e:
        raise HTTPException(409, str(e))
    except KeyError:
        raise HTTPException(404, "post não encontrado")
    except FabricaIndisponivel as e:
        raise HTTPException(503, str(e))
    audit(sc.db, sc.user.email, acao, workspace_id=sc.ws.id, target=vid, detail=detail)
    sc.db.commit()
    return {**r, "dry_run": False}


# ------------------------------------------------------------------ posts escritos pelo agente (não dependem da fábrica)

def _post_agente(x: ExecAction) -> dict:
    c = x.conteudo or {}
    return {"id": str(x.id), "marca": c.get("marca") or (x.destino_ref or "").removeprefix("marca:"), "status": x.status,
            **{k: c.get(k) if isinstance(c.get(k), str) else None for k in ("tema", "gancho", "legenda", "cta")},
            "criado": x.created_at.isoformat(), "decidido_por": x.decidido_por, "motivo": x.motivo,
            "permalink": (x.resultado or {}).get("permalink"), "publicado_em": (x.resultado or {}).get("publicado_em")}


@router.get("/w/{ws_slug}/social/agente")
def posts_do_agente(sc: Scope = Depends(scoped())) -> dict:
    """Fila de posts do agente: para aprovar, prontos para postar e publicados."""
    base = select(ExecAction).where(ExecAction.workspace_id == sc.ws.id, ExecAction.tipo == "post").order_by(ExecAction.created_at.desc())
    pega = lambda *st: [_post_agente(x) for x in sc.db.scalars(base.where(ExecAction.status.in_(st)).limit(100))]
    return {"pode_aprovar": sc.role in ("admin", "director"), "aprovar": pega("aguardando_aprovacao"),
            "prontos": pega("aprovado", "em_envio"), "publicados": pega("enviado")}


class PublicadoIn(BaseModel):
    permalink: str | None = Field(None, max_length=500, pattern=r"^https://[^\s<>\"]+$")


@router.post("/w/{ws_slug}/social/agente/{aid}/publicado")
def marcar_publicado(aid: str, body: PublicadoIn, sc: Scope = Depends(scoped("social.approve"))) -> dict:
    """A pessoa postou no app da rede e registra aqui. Só vale para post já aprovado."""
    import uuid
    from datetime import datetime, timezone
    try:
        uid = uuid.UUID(aid)
    except ValueError:
        raise HTTPException(404, "post não encontrado")
    x = sc.db.scalar(select(ExecAction).where(ExecAction.id == uid, ExecAction.workspace_id == sc.ws.id, ExecAction.tipo == "post"))
    if x is None:
        raise HTTPException(404, "post não encontrado")
    if x.status not in ("aprovado", "em_envio"):
        raise HTTPException(409, f"post está {x.status}: só dá para marcar o que foi aprovado")
    x.status = "enviado"
    x.resultado = {**(x.resultado or {}), "permalink": body.permalink, "publicado_em": datetime.now(timezone.utc).isoformat(),
                   "relatado_por": sc.user.email}
    audit(sc.db, sc.user.email, "social.publicado_a_mao", workspace_id=sc.ws.id, target=str(x.id), detail={"permalink": body.permalink})
    sc.db.commit()
    return _post_agente(x)
