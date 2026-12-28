"""Heartbeat do executor: a cada `BX_EXECUTOR_TICK_S` cada instância bate (tabela exec_beat) e uma só, com advisory
lock no Postgres, roda as tarefas devidas. Liga com BX_EXECUTOR_HEARTBEAT=true (padrão desligado); o que roda
depende do modo da integração `executor` em cada workspace (padrão off)."""
from __future__ import annotations

import logging
import os
import socket
import threading
import time
from datetime import datetime, timezone

from sqlalchemy import text

from bx.db.models import ExecutorBeat

log = logging.getLogger("bx.executor")
LOCK_KEY = 0x62784558  # "bxEX"
INSTANCIA = f"{socket.gethostname()}:{os.getpid()}"


def bater(db, agora: datetime, info: dict | None = None) -> None:
    b = db.get(ExecutorBeat, INSTANCIA)
    if b is None:
        db.add(ExecutorBeat(instancia=INSTANCIA, ultimo=agora, ticks=1, info=info or {}))
    else:
        b.ultimo, b.ticks, b.info = agora, b.ticks + 1, info or b.info
    db.commit()


def ciclo(db, plat_factory=None, agora: datetime | None = None) -> dict | None:
    from bx.executor.service import tick
    agora = agora or datetime.now(timezone.utc)
    lock = None
    try:
        if db.bind.dialect.name == "postgresql":
            lock = db.bind.connect()
            if not lock.execute(text("select pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar():
                lock.close()
                bater(db, agora, {"papel": "espera"})
                return None
        r = tick(db, agora, plat_factory)
        bater(db, agora, {"papel": "executor", **r})
        return r
    finally:
        if lock is not None:
            lock.execute(text("select pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
            lock.close()


def start_background(factory, tick_s: int) -> threading.Thread:
    from bx.executor.binaryplat import BinaryPlat

    def loop():
        time.sleep(5)
        while True:
            try:
                with factory()() as db:
                    ciclo(db, BinaryPlat.do_ambiente)
            except Exception:  # noqa: BLE001
                log.exception("batida do executor falhou")
            time.sleep(max(tick_s, 15))
    t = threading.Thread(target=loop, name="bx-executor", daemon=True)
    t.start()
    return t
