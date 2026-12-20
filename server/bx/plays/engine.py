"""Motor de Play: roda uma rotina inteira e guarda o histórico passo a passo.

Portado de Momentum/src/play.ts, mantendo o contrato que funcionou lá:
  * um passo que falha não derruba os outros: a rodada termina `partial` e o erro fica no passo;
  * passo sem integração configurada devolve `Skip(motivo)` e aparece como `skipped`;
  * uma rodada por play de cada vez (trava em memória + no banco, rodadas "running" com mais de
    3 horas são consideradas mortas);
  * foto do funil antes e depois, e o delta do que mudou.

Generalizações: o mesmo motor roda o Play do Momentum, a rotina semanal do Audit Ads e o ciclo
diário da Core. Cada play é uma lista de `Step` registrada por nome; o armazenamento é um
`PlayStore` (memória para teste, Postgres na API).
"""
from __future__ import annotations

import threading
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal, Protocol

StepStatus = Literal["ok", "error", "skipped"]
RunStatus = Literal["running", "ok", "partial", "error"]
Trigger = Literal["cli", "painel", "agenda", "api"]
Log = Callable[[str], None]
STALE_AFTER = timedelta(hours=3)


@dataclass(frozen=True)
class Skip:
    reason: str


@dataclass(frozen=True)
class Step:
    name: str
    run: Callable[[Any, Log], "str | Skip"]
    # Passos com efeito externo (envio, ligação, publicação) só rodam se o portão de política liberar;
    # `effect=True` marca o passo para o relatório e para reexecução segura.
    effect: bool = False


@dataclass
class StepRecord:
    position: int
    step: str
    status: StepStatus
    result: str
    log: str | None
    ms: int
    effect: bool = False


@dataclass
class PlayRun:
    id: int
    play: str
    workspace: str
    trigger: Trigger
    status: RunStatus
    started_at: datetime
    finished_at: datetime | None = None
    before: dict[str, float] | None = None
    after: dict[str, float] | None = None
    steps: list[StepRecord] = field(default_factory=list)

    def delta(self) -> dict[str, float]:
        if not self.before or not self.after:
            return {}
        return {k: v - self.before.get(k, 0) for k, v in self.after.items() if v - self.before.get(k, 0)}


class PlayStore(Protocol):
    def running(self, workspace: str, play: str, since: datetime) -> int | None: ...
    def open(self, run: PlayRun) -> int: ...
    def add_step(self, run_id: int, rec: StepRecord) -> None: ...
    def close(self, run_id: int, status: RunStatus, after: dict[str, float] | None) -> None: ...
    def get(self, run_id: int) -> PlayRun | None: ...


class MemoryPlayStore:
    def __init__(self) -> None:
        self.runs: dict[int, PlayRun] = {}

    def running(self, workspace, play, since):
        for r in sorted(self.runs.values(), key=lambda r: -r.id):
            if r.workspace == workspace and r.play == play and r.status == "running" and r.started_at > since:
                return r.id
        return None

    def open(self, run):
        run.id = len(self.runs) + 1
        self.runs[run.id] = run
        return run.id

    def add_step(self, run_id, rec):
        self.runs[run_id].steps.append(rec)

    def close(self, run_id, status, after):
        r = self.runs[run_id]
        r.status, r.after, r.finished_at = status, after, datetime.now(timezone.utc)

    def get(self, run_id):
        return self.runs.get(run_id)


@dataclass(frozen=True)
class PlayDefinition:
    name: str
    steps: list[Step]
    snapshot: Callable[[Any], dict[str, float]] | None = None


class PlayBusy(Exception):
    pass


_locks: dict[tuple[str, str], threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(workspace: str, play: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault((workspace, play), threading.Lock())


def run_play(defn: PlayDefinition, ctx: Any, store: PlayStore, workspace: str, trigger: Trigger = "cli",
             log: Log = lambda m: None, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> PlayRun:
    lock = _lock(workspace, defn.name)
    if not lock.acquire(blocking=False):
        raise PlayBusy(f"{defn.name} já está rodando neste processo")
    try:
        now = clock()
        if store.running(workspace, defn.name, now - STALE_AFTER) is not None:
            raise PlayBusy(f"{defn.name} já está rodando")
        before = defn.snapshot(ctx) if defn.snapshot else None
        run_id = store.open(PlayRun(0, defn.name, workspace, trigger, "running", now, before=before))
        failed = ran = 0
        try:
            for i, step in enumerate(defn.steps, start=1):
                lines: list[str] = []

                def step_log(m: str, _lines=lines) -> None:
                    _lines.append(m)
                    log(f"  {m}")

                log(f"▶ {i}/{len(defn.steps)} {step.name}")
                t0 = time.monotonic()
                status: StepStatus = "ok"
                try:
                    out = step.run(ctx, step_log)
                    if isinstance(out, Skip):
                        status, result = "skipped", out.reason
                    else:
                        result, ran = str(out), ran + 1
                except Exception as e:  # um passo nunca derruba a rodada
                    status, result = "error", f"{type(e).__name__}: {e}"
                    lines.append(traceback.format_exc(limit=3))
                    failed, ran = failed + 1, ran + 1
                ms = int((time.monotonic() - t0) * 1000)
                store.add_step(run_id, StepRecord(i, step.name, status, result, "\n".join(lines) or None, ms, step.effect))
            after = defn.snapshot(ctx) if defn.snapshot else None
            status_run: RunStatus = "ok" if failed == 0 else ("error" if failed == ran else "partial")
            store.close(run_id, status_run, after)
        except Exception:
            store.close(run_id, "error", None)
            raise
        return store.get(run_id)  # type: ignore[return-value]
    finally:
        lock.release()
