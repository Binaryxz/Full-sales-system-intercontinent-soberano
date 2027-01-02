"""Agendador do radar: roda dentro da API (thread) ou pelo CLI (`bx radar-collect`).

Com várias instâncias (Flux sobe 3), só uma coleta por vez: advisory lock de sessão no Postgres.
A thread só liga com BX_RADAR_SCHEDULER=true; nos testes e no dev fica desligada.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select, text

from bx.db.models import Competitor, RadarRun, Workspace

log = logging.getLogger("bx.radar")
LOCK_KEY = 0x62785241  # "bxRA"


def run_cycle(db, fetcher=None, limit: int = 80, sleep=None) -> dict | None:
    """Uma passada: fontes vencidas de todos os workspaces + feeds setoriais. None se outra instância está rodando."""
    from bx.radar.ai import summarizer_for
    from bx.radar.collector import Fetcher
    from bx.radar.service import collect, due_sources
    from bx.radar.sources import collect_sector_feeds
    lock = None
    if db.bind.dialect.name == "postgresql":
        lock = db.bind.connect()  # conexão própria: o lock de sessão fica nela até o fim do ciclo
        if not lock.execute(text("select pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar():
            lock.close()
            return None
    run = RadarRun(stats={})
    db.add(run)
    db.commit()
    f = fetcher or Fetcher()
    stats: dict = {"sources": 0, "changed": 0, "errors": 0, "feeds": {}}
    try:
        for ws in db.scalars(select(Workspace)).all():
            summ = summarizer_for(db, ws)
            for src in due_sources(db, ws, limit=limit):
                r = collect(db, src, f, summ, sleep)
                stats["sources"] += 1
                stats["changed"] += r.status == "changed"
                stats["errors"] += r.status == "error"
                db.commit()  # cada fonte é independente: falha numa não perde as outras
            comps = list(db.scalars(select(Competitor).where(Competitor.workspace_id == ws.id, Competitor.status == "tracked")))
            if comps:
                stats["feeds"][ws.slug] = collect_sector_feeds(db, comps, f)
                db.commit()
    finally:
        run.finished_at, run.stats = datetime.now(timezone.utc), stats
        db.commit()
        if lock is not None:
            lock.execute(text("select pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
            lock.close()
    return stats


def pode_agora(agora: datetime | None = None) -> bool:
    """Dia útil das 8h às 20h (Brasília) é do atendimento: o resumo do radar usa a mesma IA e faria fila na frente."""
    l = (agora or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/Sao_Paulo"))
    return l.weekday() >= 5 or not 8 <= l.hour < 20


def start_background(factory, tick: int) -> threading.Thread:
    def loop():
        while True:
            try:
                if not pode_agora():
                    time.sleep(tick)
                    continue
                with factory()() as db:
                    st = run_cycle(db)
                    if st and st["sources"]:
                        log.info("radar: %s", st)
            except Exception:
                log.exception("radar: ciclo falhou")
            time.sleep(tick)
    t = threading.Thread(target=loop, name="bx-radar", daemon=True)
    t.start()
    return t
