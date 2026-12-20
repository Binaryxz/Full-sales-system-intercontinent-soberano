from datetime import date

from bx.routines.volume import CORE_CADENCE, CadenceState, ChannelDay, daily_target, due_step, next_cap


def test_daily_target_uses_history_only_with_enough_data():
    est = daily_target(2, contacts_30d=10, replies_30d=3, meetings_30d=1, queued_first=5, contacted_today=0,
                       daily_limit=30, expected_reply_rate=0.1, expected_meeting_rate=0.2)
    assert est.basis == "estimativa" and est.needed_first_touches == 100
    assert len(est.warnings) == 2
    hist = daily_target(1, contacts_30d=200, replies_30d=20, meetings_30d=4, queued_first=60, contacted_today=0,
                        daily_limit=100, expected_reply_rate=0.1, expected_meeting_rate=0.2)
    assert hist.basis == "historico" and hist.needed_first_touches == 50 and hist.warnings == []


GREEN = ChannelDay(sent=100, failed=1, delivered=98, complaints_or_optouts=0, quality_errors=0, quality="GREEN")


def test_ramp_goes_up_only_when_green_and_respects_tier():
    assert next_cap(100, GREEN, tier_limit=2000).cap == 250
    assert next_cap(700, GREEN, tier_limit=2000) .cap == 700
    assert next_cap(250, GREEN, tier_limit=250).cap == 200          # tier × 0,8
    assert next_cap(100, None, tier_limit=2000).cap == 100


def test_ramp_holds_halves_and_stops():
    hold = ChannelDay(200, 2, 200, 3, 0, "GREEN")      # 1,5%: entre 1% e 2%
    assert next_cap(250, hold, 2000).action == "hold"
    halve = ChannelDay(100, 1, 98, 3, 0, "GREEN")      # > 2%
    assert next_cap(500, halve, 2000) .cap == 250
    assert next_cap(500, ChannelDay(100, 0, 100, 0, 1, "GREEN"), 2000).action == "stop"
    assert next_cap(500, ChannelDay(100, 0, 100, 0, 0, "YELLOW"), 2000).cap == 0


def test_core_cadence_d0_d3_d10_and_stops_on_reply():
    s = CadenceState(0, date(2026, 12, 1))
    assert due_step(s, date(2026, 12, 3), CORE_CADENCE) is None
    i, step = due_step(s, date(2026, 12, 4), CORE_CADENCE)
    assert i == 1 and step.template_keys == ("util_optin_v03_preferencia",)
    s2 = CadenceState(1, date(2026, 12, 4))
    assert due_step(s2, date(2026, 12, 10), CORE_CADENCE) is None
    assert due_step(s2, date(2026, 12, 11), CORE_CADENCE)[1].closes
    assert due_step(CadenceState(0, date(2026, 12, 1), replied=True), date(2026, 12, 30), CORE_CADENCE) is None
    assert due_step(CadenceState(0, date(2026, 12, 1), human_owner=True), date(2026, 12, 30), CORE_CADENCE) is None


def test_database_url_fallback(monkeypatch):
    from bx.settings import get_settings
    monkeypatch.delenv("BX_DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@h:5432/d")
    get_settings.cache_clear()
    try:
        assert get_settings().database_url == "postgresql+psycopg://u:p@h:5432/d"
    finally:
        get_settings.cache_clear()
