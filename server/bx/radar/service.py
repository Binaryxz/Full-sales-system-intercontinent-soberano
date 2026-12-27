from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx.db.models import Capability, Competitor, CompetitorCapability, CompetitorSnapshot, CompetitorSource, Workspace
from bx.radar.collector import Fetcher, diff_text, text_hash

# Cadência por tipo de fonte: notícias e Instagram quase em tempo real; páginas do site a cada 6 h.
CADENCE = {"news": timedelta(minutes=30), "instagram": timedelta(hours=1)}
SITE_CADENCE = timedelta(hours=6)


def cadence(kind: str) -> timedelta:
    return CADENCE.get(kind, SITE_CADENCE)


@dataclass
class CheckResult:
    source_id: str
    status: str          # changed | unchanged | first | error
    added: int = 0
    removed: int = 0
    error: str | None = None


def check_source(db: Db, src: CompetitorSource, fetcher: Fetcher, summarize=None) -> CheckResult:
    now = datetime.now(timezone.utc)
    res = fetcher.get(src.url)
    src.last_checked_at = now
    if res.error or res.text is None:
        src.last_status = (res.error or "sem conteúdo")[:40]
        db.add(CompetitorSnapshot(workspace_id=src.workspace_id, source_id=src.id, http_status=res.status,
                                  error=(res.error or "sem conteúdo")[:500]))
        return CheckResult(str(src.id), "error", error=res.error)
    h = text_hash(res.text)
    prev = db.scalar(select(CompetitorSnapshot).where(CompetitorSnapshot.source_id == src.id,
                                                      CompetitorSnapshot.text.is_not(None))
                     .order_by(CompetitorSnapshot.id.desc()).limit(1))
    if prev is not None and prev.content_hash == h:
        src.last_status = "sem mudança"
        return CheckResult(str(src.id), "unchanged")
    d = diff_text(prev.text if prev else None, res.text)
    first = prev is None
    summary = None
    if summarize and not first and d.text:
        try:
            from bx.radar.seed import PRODUCTS
            prods = ", ".join(PRODUCTS.get(p, p) for p in (src.competitor.products or [])) or "portfólio da Binary"
            summary = summarize(src.competitor.name, src.kind, prods, d.text)
        except Exception as e:  # IA fora do ar não impede a coleta
            summary = f"(resumo indisponível: {type(e).__name__})"
    db.add(CompetitorSnapshot(workspace_id=src.workspace_id, source_id=src.id, http_status=res.status, content_hash=h,
                              text=res.text, changed=not first, added=d.added, removed=d.removed,
                              diff=None if first else d.text, summary=summary))
    src.last_hash = h
    src.last_status = "primeira coleta" if first else "mudou"
    if not first:
        src.last_changed_at = now
    return CheckResult(str(src.id), "first" if first else "changed", d.added, d.removed)


def due_sources(db: Db, ws: Workspace, now: datetime | None = None, limit: int = 60) -> list[CompetitorSource]:
    now = now or datetime.now(timezone.utc)
    q = (select(CompetitorSource).join(Competitor)
         .where(CompetitorSource.workspace_id == ws.id, CompetitorSource.active.is_(True), Competitor.status == "tracked",
                (CompetitorSource.last_checked_at.is_(None)) | (CompetitorSource.last_checked_at < now - timedelta(minutes=30)))
         .order_by(CompetitorSource.last_checked_at.asc().nulls_first()))
    due = [s for s in db.scalars(q) if s.last_checked_at is None or s.last_checked_at <= now - cadence(s.kind)]
    return due[:limit]


def collect(db: Db, src: CompetitorSource, fetcher: Fetcher, summarize=None, sleep=None) -> CheckResult:
    """Coleta uma fonte conforme o tipo e registra o estado nela."""
    from bx.radar import sources
    if src.kind in ("news", "instagram"):
        now = datetime.now(timezone.utc)
        if src.kind == "news":
            status, n = sources.collect_gdelt(db, src, fetcher, **({"sleep": sleep} if sleep else {}))
        else:
            status, n = sources.collect_instagram(db, src, fetcher)
        src.last_checked_at, src.last_status = now, status[:40]
        if n:
            src.last_changed_at = now
        err = status.startswith("erro") or status in ("IG não configurado", "perfil inválido")
        return CheckResult(str(src.id), "error" if err else ("changed" if n else "unchanged"), added=n,
                           error=status if err else None)
    return check_source(db, src, fetcher, summarize)


def gaps(db: Db, ws: Workspace, product: str | None = None, include_suggested: bool = True) -> dict:
    """Onde estamos pior, por produto.

    - `gaps`: capacidades em que algum concorrente tem nível maior que o nosso, ordenadas por
      peso × distância para o melhor (o que mais custa em venda primeiro).
    - `unassessed`: capacidades em que concorrentes têm nível registrado mas o nosso ainda não foi
      avaliado — não viram vantagem nem lacuna até alguém registrar evidência.
    """
    q = select(Capability).where(Capability.workspace_id == ws.id)
    if product:
        q = q.where(Capability.product == product)
    caps = {c.key: c for c in db.scalars(q)}
    statuses = ("tracked", "suggested") if include_suggested else ("tracked",)
    rows = db.execute(select(CompetitorCapability, Competitor).join(Competitor, Competitor.id == CompetitorCapability.competitor_id)
                      .where(CompetitorCapability.workspace_id == ws.id, Competitor.status.in_(statuses),
                             CompetitorCapability.capability_key.in_(list(caps) or [""]))).all()
    out: dict[str, dict] = {}
    for cc, comp in rows:
        cap = caps[cc.capability_key]
        if cap.our_level is not None and cc.level <= cap.our_level:
            continue
        g = out.setdefault(cap.key, {"key": cap.key, "product": cap.product, "label": cap.label, "area": cap.area,
                                     "weight": cap.weight, "our_level": cap.our_level, "our_evidence": cap.our_evidence,
                                     "ahead": []})
        g["ahead"].append({"competitor": comp.name, "competitor_id": str(comp.id), "status": comp.status, "level": cc.level,
                           "evidence": cc.evidence, "evidence_url": cc.evidence_url})
    for g in out.values():
        g["ahead"].sort(key=lambda a: (-a["level"], a["competitor"]))
        best = g["ahead"][0]["level"]
        g["gap"] = best - (g["our_level"] or 0)
        g["score"] = g["gap"] * g["weight"]
    order = lambda g: (-g["score"], -len(g["ahead"]), g["label"])
    return {"gaps": sorted((g for g in out.values() if g["our_level"] is not None), key=order),
            "unassessed": sorted((g for g in out.values() if g["our_level"] is None), key=order)}
