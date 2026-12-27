"""Radar de concorrentes: cadastro, fontes monitoradas, histórico de mudanças e "onde estamos pior"."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import func, select

from bx.api.deps import Scope, scoped
from bx.auth.core import audit
from bx.db.models import (SOURCE_KINDS, Capability, Competitor, CompetitorAnalysis, CompetitorCapability, CompetitorItem,
                          CompetitorSnapshot, CompetitorSource, RadarRun)
from bx.radar import service
from bx.radar.collector import BlockedURL, Fetcher, check_url

router = APIRouter(prefix="/api")
_fetcher_factory = None  # testes substituem
_summarizer_factory = None
_analyst_factory = None
_sleep = None  # testes: sem espera do limite do GDELT

Status = Literal["suggested", "tracked", "archived"]
Kind = Literal[SOURCE_KINDS]  # type: ignore[valid-type]


def fetcher() -> Fetcher:
    return _fetcher_factory() if _fetcher_factory else Fetcher()


def _competitor(sc: Scope, cid: str) -> Competitor:
    try:
        key = uuid.UUID(cid)
    except ValueError:
        raise HTTPException(404, "concorrente não encontrado")
    c = sc.db.scalar(select(Competitor).where(Competitor.id == key, Competitor.workspace_id == sc.ws.id))
    if c is None:
        raise HTTPException(404, "concorrente não encontrado")
    return c


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


def _src(s: CompetitorSource) -> dict:
    return {"id": str(s.id), "kind": s.kind, "url": s.url, "active": s.active, "last_checked_at": _iso(s.last_checked_at),
            "last_status": s.last_status, "last_changed_at": _iso(s.last_changed_at)}


def _comp(c: Competitor, caps: list[CompetitorCapability] | None = None, changes: int = 0) -> dict:
    out = {"id": str(c.id), "name": c.name, "website": c.website, "category": c.category, "markets": c.markets,
           "products": c.products, "country": c.country, "instagram": c.instagram, "priority": c.priority,
           "pricing": c.pricing, "status": c.status, "price_note": c.price_note, "notes": c.notes, "sources": [_src(s) for s in c.sources],
           "changes_30d": changes,
           "last_changed_at": _iso(max((s.last_changed_at for s in c.sources if s.last_changed_at), default=None))}
    if caps is not None:
        out["capabilities"] = {k.capability_key: {"level": k.level, "evidence": k.evidence, "evidence_url": k.evidence_url}
                               for k in caps}
    return out


def _changes_by_competitor(sc: Scope) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=30)
    rows = sc.db.execute(select(CompetitorSource.competitor_id, func.count()).join(
        CompetitorSnapshot, CompetitorSnapshot.source_id == CompetitorSource.id)
        .where(CompetitorSource.workspace_id == sc.ws.id, CompetitorSnapshot.changed.is_(True),
               CompetitorSnapshot.fetched_at >= since).group_by(CompetitorSource.competitor_id)).all()
    return {cid: n for cid, n in rows}


@router.get("/w/{ws_slug}/radar")
def overview(product: str | None = None, sc: Scope = Depends(scoped("read"))) -> dict:
    comps = [c for c in sc.db.scalars(select(Competitor).where(Competitor.workspace_id == sc.ws.id, Competitor.category != "self")
                                      .order_by(Competitor.priority.desc(), Competitor.name))
             if not product or product in (c.products or [])]
    caps_rows = list(sc.db.scalars(select(CompetitorCapability).where(CompetitorCapability.workspace_id == sc.ws.id)))
    by_comp: dict = {}
    for r in caps_rows:
        by_comp.setdefault(r.competitor_id, []).append(r)
    changes = _changes_by_competitor(sc)
    cq = select(Capability).where(Capability.workspace_id == sc.ws.id)
    if product:
        cq = cq.where(Capability.product == product)
    capabilities = [{"key": c.key, "product": c.product, "area": c.area, "label": c.label, "weight": c.weight,
                     "our_level": c.our_level, "our_evidence": c.our_evidence}
                    for c in sc.db.scalars(cq.order_by(Capability.product, Capability.area, Capability.key))]
    from bx.radar.seed import PRODUCTS
    g = service.gaps(sc.db, sc.ws, product)
    me = sc.db.scalar(select(Competitor).where(Competitor.workspace_id == sc.ws.id, Competitor.category == "self"))
    return {"products": PRODUCTS, "product": product, "capabilities": capabilities, "self": _comp(me) if me else None,
            "competitors": [_comp(c, by_comp.get(c.id, []), changes.get(c.id, 0)) for c in comps],
            "gaps": g["gaps"], "unassessed": g["unassessed"],
            "counts": {s: sum(1 for c in comps if c.status == s) for s in ("suggested", "tracked", "archived")}}


@router.get("/w/{ws_slug}/radar/feed")
def feed(limit: int = 60, kind: str | None = None, competitor: str | None = None, sc: Scope = Depends(scoped("read"))) -> dict:
    """Linha do tempo: mudanças de site, notícias e posts do Instagram (mais novos primeiro)."""
    limit = max(1, min(limit, 200))
    out: list[dict] = []
    cid = uuid.UUID(competitor) if competitor and _is_uuid(competitor) else None
    if kind in (None, "site"):
        q = (select(CompetitorSnapshot, CompetitorSource, Competitor)
             .join(CompetitorSource, CompetitorSource.id == CompetitorSnapshot.source_id)
             .join(Competitor, Competitor.id == CompetitorSource.competitor_id)
             .where(CompetitorSnapshot.workspace_id == sc.ws.id,
                    (CompetitorSnapshot.changed.is_(True)) | (CompetitorSnapshot.error.is_not(None))))
        if cid:
            q = q.where(Competitor.id == cid)
        for snap, src, c in sc.db.execute(q.order_by(CompetitorSnapshot.id.desc()).limit(limit)).all():
            out.append({"id": f"s{snap.id}", "type": "site", "at": _iso(snap.fetched_at), "competitor": c.name,
                        "competitor_id": str(c.id), "kind": src.kind, "url": src.url, "added": snap.added,
                        "removed": snap.removed, "diff": snap.diff, "summary": snap.summary, "error": snap.error})
    if kind in (None, "news", "instagram"):
        q = (select(CompetitorItem, Competitor).join(Competitor, Competitor.id == CompetitorItem.competitor_id)
             .where(CompetitorItem.workspace_id == sc.ws.id,
                    CompetitorItem.kind.in_((kind,) if kind else ("news", "instagram"))))
        if cid:
            q = q.where(Competitor.id == cid)
        for it, c in sc.db.execute(q.order_by(CompetitorItem.id.desc()).limit(limit)).all():
            out.append({"id": f"i{it.id}", "type": it.kind, "at": _iso(it.published_at or it.fetched_at), "competitor": c.name,
                        "competitor_id": str(c.id), "title": it.title, "url": it.url, "outlet": it.outlet,
                        "metrics": it.metrics})
    out.sort(key=lambda x: x["at"] or "", reverse=True)
    return {"items": out[:limit]}


def _is_uuid(v: str) -> bool:
    try:
        uuid.UUID(v)
        return True
    except ValueError:
        return False


@router.get("/w/{ws_slug}/radar/status")
def status(sc: Scope = Depends(scoped("read"))) -> dict:
    from bx.radar.ai import mode
    from bx.radar.service import CADENCE, SITE_CADENCE
    from bx.settings import get_settings
    s = get_settings()
    last = sc.db.scalar(select(RadarRun).order_by(RadarRun.id.desc()).limit(1))
    return {"scheduler": s.radar_scheduler, "tick_seconds": s.radar_tick_seconds,
            "last_run": {"started_at": _iso(last.started_at), "finished_at": _iso(last.finished_at), "stats": last.stats}
            if last else None,
            "cadence_minutes": {**{k: int(v.total_seconds() // 60) for k, v in CADENCE.items()},
                                "site": int(SITE_CADENCE.total_seconds() // 60)},
            "instagram_configured": bool(s.radar_ig_user_id), "news": ["GDELT"] + [f for f in s.radar_news_feeds.split(",") if f],
            "ai_mode": mode(sc.db, sc.ws), "ai_key_configured": bool(s.radar_ai_key)}


class CompetitorIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    website: HttpUrl | None = None
    instagram: str | None = Field(default=None, max_length=300)
    category: str = Field(default="other", max_length=40)
    products: list[str] = Field(default_factory=list, max_length=10)
    markets: list[str] = Field(default_factory=list, max_length=20)
    status: Status = "tracked"
    price_note: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=4000)


class CompetitorPatch(BaseModel):
    status: Status | None = None
    website: HttpUrl | None = None
    instagram: str | None = Field(default=None, max_length=300)
    price_note: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=4000)
    category: str | None = Field(default=None, max_length=40)
    products: list[str] | None = Field(default=None, max_length=10)
    markets: list[str] | None = Field(default=None, max_length=20)
    priority: bool | None = None
    pricing: dict[str, str | float | int] | None = Field(default=None, max_length=40)


def _safe(url: str) -> None:
    try:
        check_url(url, dns=False)
    except BlockedURL as e:
        raise HTTPException(422, f"URL não permitida: {e}")


@router.post("/w/{ws_slug}/radar/competitors", status_code=201)
def create(body: CompetitorIn, sc: Scope = Depends(scoped("radar.write"))) -> dict:
    old = sc.db.scalar(select(Competitor).where(Competitor.workspace_id == sc.ws.id, func.lower(Competitor.name) == body.name.lower()))
    if old is not None and old.status != "archived":
        raise HTTPException(409, "concorrente já cadastrado")
    if old is not None:  # cadastrar de novo um removido = reativar, com o histórico
        patch = CompetitorPatch(status="tracked", website=body.website, instagram=body.instagram,
                                products=body.products or None)
        return update(str(old.id), patch, sc)
    site = str(body.website) if body.website else None
    if site:
        _safe(site)
    from bx.radar.sources import ig_username
    if body.instagram and not ig_username(body.instagram):
        raise HTTPException(422, "Instagram inválido: use @perfil ou https://www.instagram.com/perfil/")
    ig = f"https://www.instagram.com/{ig_username(body.instagram)}/" if body.instagram else None
    c = Competitor(workspace_id=sc.ws.id, name=body.name.strip(), website=site, category=body.category, markets=body.markets,
                   products=body.products, instagram=ig,
                   status=body.status, price_note=body.price_note, notes=body.notes)
    sc.db.add(c)
    sc.db.flush()
    if site:
        sc.db.add(CompetitorSource(workspace_id=sc.ws.id, competitor_id=c.id, kind="homepage", url=site))
    from bx.radar.seed import add_standard_sources
    add_standard_sources(sc.db, sc.ws, c, ig)
    audit(sc.db, sc.user.email, "radar.competitor.create", workspace_id=sc.ws.id, target=c.name)
    sc.db.commit()
    sc.db.refresh(c)
    return _comp(c, [])


@router.delete("/w/{ws_slug}/radar/competitors/{cid}")
def archive(cid: str, sc: Scope = Depends(scoped("radar.write"))) -> dict:
    """Remover = arquivar: para de coletar, some das listas, mas o histórico fica (dá para reativar)."""
    c = _competitor(sc, cid)
    if c.category == "self":
        raise HTTPException(409, "a referência Binary XZ não pode ser removida")
    c.status = "archived"
    for s in c.sources:
        s.active = False
    audit(sc.db, sc.user.email, "radar.competitor.archive", workspace_id=sc.ws.id, target=c.name)
    sc.db.commit()
    return {"id": str(c.id), "status": c.status}


@router.get("/w/{ws_slug}/radar/competitors/{cid}")
def detail(cid: str, sc: Scope = Depends(scoped("read"))) -> dict:
    c = _competitor(sc, cid)
    caps = list(sc.db.scalars(select(CompetitorCapability).where(CompetitorCapability.competitor_id == c.id)))
    an = sc.db.scalar(select(CompetitorAnalysis).where(CompetitorAnalysis.competitor_id == c.id)
                      .order_by(CompetitorAnalysis.id.desc()).limit(1))
    return {**_comp(c, caps), "analysis": _analysis(an) if an else None,
            "feed": feed(limit=30, kind=None, competitor=str(c.id), sc=sc)["items"]}


def _analysis(a: CompetitorAnalysis) -> dict:
    return {"id": a.id, "created_at": _iso(a.created_at), "created_by": a.created_by, "mode": a.mode, "model": a.model,
            "comparison": a.comparison, "narrative": a.narrative}


@router.post("/w/{ws_slug}/radar/competitors/{cid}/analysis", status_code=201)
def analyze(cid: str, sc: Scope = Depends(scoped("radar.write"))) -> dict:
    from bx.radar import analysis
    from bx.radar.ai import analyst_for
    from bx.settings import get_settings
    c = _competitor(sc, cid)
    comp = analysis.compare(sc.db, sc.ws, c)
    run, m = (_analyst_factory(sc) if _analyst_factory else analyst_for(sc.db, sc.ws))
    narrative = None
    if run:
        try:
            narrative = run(analysis.PROMPT, analysis.narrative_input(sc.db, c, comp))
        except Exception as e:  # IA fora do ar: a comparação de dados continua valendo
            narrative = f"(narrativa indisponível: {type(e).__name__})"
    elif m == "off":
        narrative = None
    a = CompetitorAnalysis(workspace_id=sc.ws.id, competitor_id=c.id, created_by=sc.user.email, mode=m, comparison=comp,
                           narrative=narrative, model=get_settings().radar_ai_model if m == "on" and run else None)
    sc.db.add(a)
    audit(sc.db, sc.user.email, "radar.analysis", workspace_id=sc.ws.id, target=c.name, detail={"mode": m, "tally": comp["tally"]})
    sc.db.commit()
    return _analysis(a)


@router.patch("/w/{ws_slug}/radar/competitors/{cid}")
def update(cid: str, body: CompetitorPatch, sc: Scope = Depends(scoped("radar.write"))) -> dict:
    c = _competitor(sc, cid)
    changed = body.model_dump(exclude_none=True, mode="json")
    from bx.radar.seed import add_standard_sources
    from bx.radar.sources import ig_username
    if "website" in changed:
        _safe(changed["website"])
        if not any(s.url == changed["website"] for s in c.sources):
            sc.db.add(CompetitorSource(workspace_id=sc.ws.id, competitor_id=c.id, kind="homepage", url=changed["website"]))
    if "instagram" in changed:
        if not ig_username(changed["instagram"]):
            raise HTTPException(422, "Instagram inválido: use @perfil ou https://www.instagram.com/perfil/")
        changed["instagram"] = f"https://www.instagram.com/{ig_username(changed['instagram'])}/"
        for s in c.sources:
            if s.kind == "instagram" and s.url != changed["instagram"]:
                s.active = False
    for k, v in changed.items():
        setattr(c, k, v)
    if changed.get("status") == "archived":
        for s in c.sources:
            s.active = False
    elif changed.get("status") == "tracked":
        for s in c.sources:
            if s.kind != "instagram" or s.url == c.instagram:
                s.active = True
    sc.db.flush()
    sc.db.refresh(c)
    add_standard_sources(sc.db, sc.ws, c, c.instagram)
    audit(sc.db, sc.user.email, "radar.competitor.update", workspace_id=sc.ws.id, target=c.name, detail=changed)
    sc.db.commit()
    return _comp(c)


class SourceIn(BaseModel):
    kind: Kind = "other"
    url: HttpUrl


@router.post("/w/{ws_slug}/radar/competitors/{cid}/sources", status_code=201)
def add_source(cid: str, body: SourceIn, sc: Scope = Depends(scoped("radar.write"))) -> dict:
    c = _competitor(sc, cid)
    url = str(body.url)
    _safe(url)
    if any(s.url == url for s in c.sources):
        raise HTTPException(409, "fonte já cadastrada")
    s = CompetitorSource(workspace_id=sc.ws.id, competitor_id=c.id, kind=body.kind, url=url)
    sc.db.add(s)
    audit(sc.db, sc.user.email, "radar.source.add", workspace_id=sc.ws.id, target=c.name, detail={"kind": body.kind, "url": url})
    sc.db.commit()
    return _src(s)


@router.delete("/w/{ws_slug}/radar/competitors/{cid}/sources/{sid}")
def remove_source(cid: str, sid: str, sc: Scope = Depends(scoped("radar.write"))) -> dict:
    c = _competitor(sc, cid)
    s = next((s for s in c.sources if str(s.id) == sid), None)
    if s is None:
        raise HTTPException(404, "fonte não encontrada")
    s.active = False  # mantém o histórico
    audit(sc.db, sc.user.email, "radar.source.disable", workspace_id=sc.ws.id, target=c.name, detail={"url": s.url})
    sc.db.commit()
    return _src(s)


class CapabilityIn(BaseModel):
    level: int = Field(ge=0, le=3)
    evidence: str = Field(min_length=3, max_length=2000)
    evidence_url: HttpUrl | None = None


@router.put("/w/{ws_slug}/radar/competitors/{cid}/capabilities/{key}")
def set_capability(cid: str, key: str, body: CapabilityIn, sc: Scope = Depends(scoped("radar.write"))) -> dict:
    c = _competitor(sc, cid)
    if not sc.db.scalar(select(Capability.id).where(Capability.workspace_id == sc.ws.id, Capability.key == key)):
        raise HTTPException(404, "capacidade não encontrada")
    row = sc.db.scalar(select(CompetitorCapability).where(CompetitorCapability.competitor_id == c.id,
                                                          CompetitorCapability.capability_key == key))
    before = row.level if row else None
    if row is None:
        row = CompetitorCapability(workspace_id=sc.ws.id, competitor_id=c.id, capability_key=key, level=body.level)
        sc.db.add(row)
    row.level, row.evidence = body.level, body.evidence
    row.evidence_url = str(body.evidence_url) if body.evidence_url else None
    row.updated_by, row.updated_at = sc.user.email, datetime.now(timezone.utc)
    audit(sc.db, sc.user.email, "radar.capability.set", workspace_id=sc.ws.id, target=f"{c.name}:{key}",
          detail={"before": before, "after": body.level})
    sc.db.commit()
    return {"capability": key, "level": row.level}


class OurLevelIn(BaseModel):
    our_level: int | None = Field(ge=0, le=3)
    our_evidence: str = Field(min_length=3, max_length=2000)


@router.put("/w/{ws_slug}/radar/capabilities/{key}")
def set_our_level(key: str, body: OurLevelIn, sc: Scope = Depends(scoped("fronts.write"))) -> dict:
    """Nosso nível só muda com evidência e por diretor/admin: é o que impede o radar de virar autoelogio."""
    cap = sc.db.scalar(select(Capability).where(Capability.workspace_id == sc.ws.id, Capability.key == key))
    if cap is None:
        raise HTTPException(404, "capacidade não encontrada")
    before = cap.our_level
    cap.our_level, cap.our_evidence = body.our_level, body.our_evidence
    audit(sc.db, sc.user.email, "radar.our_level.set", workspace_id=sc.ws.id, target=key,
          detail={"before": before, "after": body.our_level})
    sc.db.commit()
    return {"key": key, "our_level": cap.our_level}


@router.post("/w/{ws_slug}/radar/competitors/{cid}/check")
def check_now(cid: str, sc: Scope = Depends(scoped("radar.write"))) -> dict:
    c = _competitor(sc, cid)
    if c.status != "tracked":
        raise HTTPException(409, "só concorrentes monitorados (tracked) são coletados")
    f = fetcher()
    from bx.radar.ai import summarizer_for
    summ = summarizer_for(sc.db, sc.ws, _summarizer_factory) if _summarizer_factory else summarizer_for(sc.db, sc.ws)
    results = [service.collect(sc.db, s, f, summ, sleep=_sleep).__dict__ for s in c.sources if s.active]
    audit(sc.db, sc.user.email, "radar.check", workspace_id=sc.ws.id, target=c.name,
          detail={"sources": len(results), "changed": sum(r["status"] == "changed" for r in results)})
    sc.db.commit()
    return {"results": results}


@router.get("/w/{ws_slug}/radar/sources/{sid}/history")
def history(sid: str, sc: Scope = Depends(scoped("read"))) -> dict:
    try:
        key = uuid.UUID(sid)
    except ValueError:
        raise HTTPException(404, "fonte não encontrada")
    src = sc.db.scalar(select(CompetitorSource).where(CompetitorSource.id == key, CompetitorSource.workspace_id == sc.ws.id))
    if src is None:
        raise HTTPException(404, "fonte não encontrada")
    snaps = sc.db.scalars(select(CompetitorSnapshot).where(CompetitorSnapshot.source_id == src.id)
                          .order_by(CompetitorSnapshot.id.desc()).limit(50))
    return {"source": _src(src), "items": [{"id": s.id, "at": _iso(s.fetched_at), "changed": s.changed, "added": s.added,
                                            "removed": s.removed, "diff": s.diff, "summary": s.summary, "error": s.error} for s in snaps]}
