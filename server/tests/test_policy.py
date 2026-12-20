from datetime import datetime, timezone

from bx.policy.gate import Action, KillSwitch, PolicyContext, Risk, SendWindow, evaluate
from bx.policy.voice import next_window, normalize_phone

MON_11_BRT = datetime(2026, 12, 21, 14, 0, tzinfo=timezone.utc)   # segunda 11h em São Paulo
SAT_11_BRT = datetime(2026, 12, 19, 14, 0, tzinfo=timezone.utc)


def ctx(**kw):
    base = dict(
        is_suppressed=lambda ws, ch, k: False,
        has_consent=lambda ws, ch, k, p: True,
        human_takeover=lambda ws, k: False,
        mode_for=lambda ws, i: "on",
        allowlist=lambda ws: frozenset(),
        window_for=lambda a: SendWindow("America/Sao_Paulo"),
    )
    base.update(kw)
    return PolicyContext(**base)


def act(**kw):
    base = dict(workspace="binary", kind="followup", channel="whatsapp", recipient_key="+5511999990000",
                market="br", product="fintech", integration="chatwoot")
    base.update(kw)
    return Action(**base)


def test_happy_path_r2_executes():
    assert evaluate(act(), ctx(), MON_11_BRT).outcome == "execute"


def test_no_consent_blocks_even_if_model_wants():   # bloqueador 2
    v = evaluate(act(kind="call", channel="voice", approved_by="diretor"), ctx(has_consent=lambda *a: False), MON_11_BRT)
    assert v.outcome == "block" and "consentimento" in v.reason


def test_suppression_beats_everything():              # bloqueador 3
    v = evaluate(act(approved_by="diretor"), ctx(is_suppressed=lambda *a: True), MON_11_BRT)
    assert v.outcome == "block" and "suprimido" in v.reason


def test_human_takeover_blocks_ai_reply():            # bloqueador 4
    v = evaluate(act(kind="reply", service_window_open=True), ctx(human_takeover=lambda *a: True), MON_11_BRT)
    assert v.outcome == "block" and "humano" in v.reason


def test_kill_switch_stops_outbound_but_not_replies():   # bloqueador 8 + regra PAUSA da Core
    k = ctx(kill_switches=[KillSwitch("channel", "whatsapp", reason="PAUSA: conta travada")])
    assert evaluate(act(kind="followup"), k, MON_11_BRT).outcome == "block"
    assert evaluate(act(kind="reply", service_window_open=True), k, MON_11_BRT).outcome == "execute"
    other_ws = evaluate(act(workspace="core"), ctx(kill_switches=[KillSwitch("workspace", "binary")]), MON_11_BRT)
    assert other_ws.outcome == "execute"


def test_modes():
    assert evaluate(act(), ctx(mode_for=lambda *a: "off"), MON_11_BRT).outcome == "block"
    assert evaluate(act(), ctx(mode_for=lambda *a: "dry_run"), MON_11_BRT).outcome == "simulate"
    assert evaluate(act(), ctx(mode_for=lambda *a: "allowlist"), MON_11_BRT).outcome == "block"
    ok = ctx(mode_for=lambda *a: "allowlist", allowlist=lambda ws: frozenset({"+5511999990000"}))
    assert evaluate(act(), ok, MON_11_BRT).outcome == "execute"


def test_first_touch_needs_approval_and_weekend_blocks():
    assert evaluate(act(kind="first_touch"), ctx(), MON_11_BRT).outcome == "needs_approval"
    assert evaluate(act(kind="first_touch", approved_by="d"), ctx(), MON_11_BRT).outcome == "execute"
    assert evaluate(act(kind="first_touch", approved_by="d"), ctx(), SAT_11_BRT).outcome == "block"


def test_closed_24h_window_blocks_free_text_reply():
    assert evaluate(act(kind="reply", service_window_open=False), ctx(), MON_11_BRT).outcome == "block"


def test_forbidden_and_unknown_kinds_are_r4():
    v = evaluate(act(forbidden_reason="persona falsa"), ctx(), MON_11_BRT)
    assert v.outcome == "block" and v.risk is Risk.R4
    assert evaluate(act(kind="mass_dm"), ctx(), MON_11_BRT).outcome == "block"


def test_fail_closed_on_error():
    def boom(*a):
        raise ConnectionError("db down")
    assert evaluate(act(), ctx(has_consent=boom), MON_11_BRT).outcome == "block"


def test_voice_helpers_from_omnichannel():
    assert normalize_phone("+55 (11) 99999-0000") == "+5511999990000"
    assert normalize_phone("11999990000") is None
    nxt = next_window("Europe/London", "09:00-18:00", "1-5", SAT_11_BRT)
    assert nxt.isoweekday() == 1 and nxt.hour == 9
