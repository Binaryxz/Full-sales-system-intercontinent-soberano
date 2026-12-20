import threading
from datetime import datetime, timedelta, timezone

import pytest

from bx.plays.engine import MemoryPlayStore, PlayBusy, PlayDefinition, PlayRun, Skip, Step, run_play


def counter_play(state):
    def collect(ctx, log):
        log("coletando")
        ctx["leads"] += 3
        return "3 leads novos"

    def broken(ctx, log):
        raise RuntimeError("Apify fora do ar")

    def needs_key(ctx, log):
        return Skip("Apify sem chave")

    def queue(ctx, log):
        ctx["fila"] += 2
        return "2 na fila"

    return PlayDefinition("momentum", [Step("Coleta", collect), Step("Perfis", broken),
                                       Step("Concorrentes", needs_key), Step("Fila", queue, effect=True)],
                          snapshot=lambda ctx: {"leads": ctx["leads"], "fila": ctx["fila"]})


def test_play_failure_does_not_stop_other_steps_and_records_everything():
    ctx = {"leads": 10, "fila": 0}
    run = run_play(counter_play(ctx), ctx, MemoryPlayStore(), "binary")
    assert run.status == "partial"
    assert [(s.step, s.status) for s in run.steps] == [
        ("Coleta", "ok"), ("Perfis", "error"), ("Concorrentes", "skipped"), ("Fila", "ok")]
    assert "Apify fora do ar" in run.steps[1].result and run.steps[0].log == "coletando"
    assert run.steps[3].effect is True
    assert run.delta() == {"leads": 3, "fila": 2}


def test_play_all_failing_is_error_and_all_ok_is_ok():
    boom = PlayDefinition("x", [Step("a", lambda c, l: 1 / 0)])
    assert run_play(boom, {}, MemoryPlayStore(), "binary").status == "error"
    fine = PlayDefinition("y", [Step("a", lambda c, l: "ok"), Step("b", lambda c, l: Skip("off"))])
    assert run_play(fine, {}, MemoryPlayStore(), "binary").status == "ok"


def test_play_runs_one_at_a_time_per_workspace():
    store = MemoryPlayStore()
    now = datetime.now(timezone.utc)
    store.open(PlayRun(0, "momentum", "binary", "agenda", "running", now - timedelta(minutes=5)))
    with pytest.raises(PlayBusy):
        run_play(PlayDefinition("momentum", []), {}, store, "binary")
    # workspace diferente e rodada antiga (morta há > 3 h) não bloqueiam
    run_play(PlayDefinition("momentum", []), {}, store, "core")
    old = MemoryPlayStore()
    old.open(PlayRun(0, "momentum", "binary", "agenda", "running", now - timedelta(hours=4)))
    assert run_play(PlayDefinition("momentum", []), {}, old, "binary").status == "ok"


def test_play_concurrent_calls_in_process_are_rejected():
    gate, release = threading.Event(), threading.Event()

    def slow(ctx, log):
        gate.set()
        release.wait(2)
        return "ok"

    defn = PlayDefinition("slow", [Step("s", slow)])
    store = MemoryPlayStore()
    t = threading.Thread(target=run_play, args=(defn, {}, store, "binary"))
    t.start()
    gate.wait(2)
    with pytest.raises(PlayBusy):
        run_play(defn, {}, store, "binary")
    release.set()
    t.join()
