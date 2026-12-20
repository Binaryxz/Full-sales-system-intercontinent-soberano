import pytest

from bx.ai.polimata import Polimata, PolimataError, guard
from bx.auth.core import can


def g(tool, mode="on", role="director", killed=False, ws="binary", core_ok=False):
    return guard(tool, mode=mode, role=role, killed=killed, workspace_slug=ws, core_training_authorized=core_ok, can=can)


def test_reads_always_pass_actions_off_by_default():
    assert g("status", mode="off").allowed
    d = g("criar_ia", mode="off")
    assert not d.allowed and "off" in d.reason


def test_dry_run_simulates():
    d = g("rodar", mode="dry_run")
    assert d.allowed and d.simulate


def test_kill_switch_blocks_but_matar_still_works():
    assert not g("treinar_na_forja", killed=True).allowed
    assert g("matar", killed=True, mode="off").allowed


def test_roles():
    assert not g("criar_ia", role="analyst").allowed
    assert g("treinar_na_forja", role="data_steward").allowed
    assert not g("aprovar", role="data_steward").allowed


def test_core_isolation_on_training():
    assert not g("treinar_na_forja", ws="core").allowed
    assert g("treinar_na_forja", ws="core", core_ok=True).allowed


def test_unknown_tool_denied_and_policy_failure_closes():
    assert not g("apagar_tudo").allowed
    boom = guard("rodar", mode="on", role="director", killed=False, workspace_slug="binary",
                 core_training_authorized=False, can=lambda *_: 1 / 0)
    assert not boom.allowed and "erro" in boom.reason


def test_client_parses_and_raises():
    def t(p):
        if p["params"].get("name") == "ruim":
            return {"jsonrpc": "2.0", "id": p["id"], "result": {"isError": True, "content": [{"type": "text", "text": "falhou"}]}}
        return {"jsonrpc": "2.0", "id": p["id"], "result": {"content": [{"type": "text", "text": "ok"}]}}
    c = Polimata(t)
    assert c.call("status") == "ok"
    with pytest.raises(PolimataError):
        c.call("ruim")
