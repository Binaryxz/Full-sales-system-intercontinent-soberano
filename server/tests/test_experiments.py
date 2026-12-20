import random
from datetime import datetime, timezone

import pytest

from bx.experiments.allocator import Arm, NoEligibleArm, choose
from bx.experiments.assignment import MemoryAssignmentStore, assign
from bx.experiments.guardrails import ArmCounts, channel_health, decide, evaluate_arm
from bx.experiments.interleave import Unit, interleaved_batches, stratified_cycle
from bx.experiments.stats import n_required, z_two_proportions

NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)


# ---- bloqueador 1: todas as variantes pausadas ------------------------------------------------
def test_all_paused_raises_and_never_returns_an_arm():
    arms = [Arm("A", "paused", is_control=True), Arm("B", "paused"), Arm("C", "killed")]
    for seed in range(200):
        with pytest.raises(NoEligibleArm):
            choose(arms, random.Random(seed))


def test_all_paused_assign_blocks_send_and_records_nothing():
    store = MemoryAssignmentStore()
    d = assign(store, "E1", "p1", [Arm("A", "paused"), Arm("B", "paused")], random.Random(1))
    assert not d.allowed and d.arm_id is None and d.reason.startswith("no_eligible_arm")
    assert store.rows == {}


def test_legacy_europa_allocator_had_the_bug():
    """Documenta o comportamento antigo (`live or variants[:1]`) que este motor elimina."""
    variants, paused = ["A", "B"], {"A", "B"}
    legacy_live = [v for v in variants if v not in paused] or variants[:1]
    assert legacy_live == ["A"]  # o legado enviaria A


def test_empty_interleave_raises():
    with pytest.raises(NoEligibleArm):
        stratified_cycle([Unit("p1")], [Arm("A", "paused")], "E1", MemoryAssignmentStore(), NOW)


# ---- atribuição imutável -------------------------------------------------------------------------
def test_assignment_is_sticky_and_never_switches_silently():
    store = MemoryAssignmentStore()
    arms = [Arm("A", is_control=True), Arm("B")]
    first = assign(store, "E1", "p1", arms, random.Random(7))
    for seed in range(50):
        again = assign(store, "E1", "p1", arms, random.Random(seed))
        assert again.arm_id == first.arm_id
    paused = [Arm(a.arm_id, "paused" if a.arm_id == first.arm_id else "active", a.is_control) for a in arms]
    blocked = assign(store, "E1", "p1", paused, random.Random(3))
    assert not blocked.allowed and blocked.arm_id == first.arm_id
    assert blocked.reason == "assigned_arm_paused"


def test_single_active_arm_and_paused_arms_never_chosen():
    arms = [Arm("A", "paused"), Arm("B"), Arm("C", "closed")]
    assert {choose(arms, random.Random(s)).arm_id for s in range(100)} == {"B"}


def test_choice_is_reproducible_with_seed():
    arms = [Arm("A", is_control=True, trials=100, reward=5), Arm("B", trials=100, reward=9)]
    a = [choose(arms, random.Random(42)).arm_id for _ in range(1)]
    b = [choose(arms, random.Random(42)).arm_id for _ in range(1)]
    assert a == b


def test_control_floor_keeps_control_alive():
    arms = [Arm("A", is_control=True, trials=1000, reward=1), Arm("B", trials=1000, reward=200)]
    rng = random.Random(0)
    picks = [choose(arms, rng, exploration=0.0, min_control_share=0.3).arm_id for _ in range(2000)]
    assert 0.25 < picks.count("A") / len(picks) < 0.35


# ---- modelo de disparo da Core -----------------------------------------------------------------
def test_interleave_stratified_and_alternating():
    store = MemoryAssignmentStore()
    arms = [Arm("A", is_control=True), Arm("B"), Arm("C")]
    units = [Unit(f"adv{i}", "advocacia") for i in range(6)] + [Unit(f"con{i}", "contabilidade") for i in range(3)]
    out = stratified_cycle(units, arms, "E2", store, NOW)
    adv = [arm for u, arm in out if u.stratum == "advocacia"]
    con = [arm for u, arm in out if u.stratum == "contabilidade"]
    assert adv == ["A", "B", "C", "A", "B", "C"] and con == ["A", "B", "C"]
    order = [arm for arm, _ in interleaved_batches(out, ["A", "B", "C"], batch_size=2)]
    assert order == ["A", "B", "C", "A", "B", "C"]


def test_interleave_weights_and_keeps_previous_assignment():
    store = MemoryAssignmentStore()
    arms = [Arm("A", is_control=True), Arm("B", weight=2)]
    first = stratified_cycle([Unit(str(i)) for i in range(6)], arms, "E3", store, NOW)
    assert [a for _, a in first] == ["A", "B", "B", "A", "B", "B"]
    paused_b = [Arm("A", is_control=True), Arm("B", "paused")]
    second = stratified_cycle([Unit("1"), Unit("0"), Unit("new")], paused_b, "E3", store, NOW)
    assert [(u.unit_id, a) for u, a in second] == [("0", "A"), ("new", "A")]  # "1" era B: bloqueado


# ---- estatística: equivalência com o legado da Core -------------------------------------------
def _legacy_n(base, efeito_rel=1.0):
    p1, p2 = base, base * (1 + efeito_rel)
    pm = (p1 + p2) / 2
    num = (1.96 * (2 * pm * (1 - pm)) ** 0.5 + 0.8416 * (p1 * (1 - p1) + p2 * (1 - p2)) ** 0.5) ** 2
    return int(num / (p2 - p1) ** 2) + 1


@pytest.mark.parametrize("base", [0.004, 0.008, 0.02, 0.068])
def test_stats_n_required_matches_legacy(base):
    assert abs(n_required(base) - _legacy_n(base)) <= 1


def test_stats_z_matches_core_e2_result():
    # E2 da Core: C 14/205 vs A 4/202, registrado como z ≈ 2,4
    assert z_two_proportions(4, 202, 14, 205) == pytest.approx(2.5, abs=0.15)


# ---- guardrails ---------------------------------------------------------------------------------
def test_guardrail_kill_on_complaints():
    assert evaluate_arm(ArmCounts("B", sent=120, delivered=100, complaints=2)).action == "kill"
    assert evaluate_arm(ArmCounts("B", sent=120, delivered=100, complaints=1)).action == "keep"


def test_guardrail_pause_rules_from_europa():
    assert evaluate_arm(ArmCounts("B", sent=100, delivered=100, opt_outs=4)).action == "pause"
    assert evaluate_arm(ArmCounts("B", sent=100, delivered=100, blocks=2)).action == "pause"
    assert evaluate_arm(ArmCounts("B", sent=90, failed_131049=10)).action == "pause"
    assert evaluate_arm(ArmCounts("B", sent=50, delivered=50, opt_outs=10)).action == "keep"  # amostra pequena


def test_channel_health_stops():
    assert channel_health(["", "", ""]).action == "continue"
    assert channel_health(["Spam Rate limit hit", "", "", "", "spam"]).action == "stop_day"
    assert channel_health(["", "Business Account locked"]).action == "stop_all"


def test_decide_never_before_n_and_winner_after():
    n = n_required(0.02)  # pré-registrado
    early = decide([ArmCounts("A", delivered=50, successes=1, is_control=True), ArmCounts("C", delivered=50, successes=10)], n)
    assert early.status == "running" and early.n_target == n
    done = decide([ArmCounts("A", delivered=n, successes=int(n * 0.02), is_control=True),
                   ArmCounts("C", delivered=n, successes=int(n * 0.08))], n)
    assert done.status == "winner" and done.winner == "C"
    tie = decide([ArmCounts("A", delivered=n, successes=int(n * 0.02), is_control=True),
                  ArmCounts("C", delivered=n, successes=int(n * 0.021))], n)
    assert tie.status == "tie_needs_human"
