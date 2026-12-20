"""Fatia 1 ponta a ponta contra Postgres real (marcador pg).

BX_TEST_DATABASE_URL aponta para um banco descartável: o schema é recriado pela migração Alembic.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

URL = os.environ.get("BX_TEST_DATABASE_URL")
pytestmark = [pytest.mark.pg, pytest.mark.skipif(not URL, reason="BX_TEST_DATABASE_URL não definido")]

PW = "senha-de-teste-123"


@pytest.fixture(scope="module")
def app_client():
    os.environ.update(BX_DATABASE_URL=URL, BX_COOKIE_SECURE="false", BX_ENV="test")
    from sqlalchemy import create_engine, text
    eng = create_engine(URL)
    with eng.begin() as c:
        c.execute(text("drop schema public cascade; create schema public"))
    eng.dispose()
    root = Path(__file__).resolve().parent.parent
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, check=True, env=os.environ.copy())

    from bx.settings import get_settings
    get_settings.cache_clear()
    from bx.db.session import factory
    from bx.seed import create_user, seed, seed_demo
    with factory()() as db:
        seed(db)
        seed_demo(db)
        create_user(db, "diretor@binaryxz.com", "Diretor", PW, {"binary": "director"})
        create_user(db, "analista@binaryxz.com", "Analista", PW, {"binary": "analyst"})
        create_user(db, "leitor@binaryxz.com", "Leitor", PW, {"binary": "analyst"})
        create_user(db, "core@corebr.io", "Core", PW, {"core": "operator"})
        db.commit()
    from fastapi.testclient import TestClient
    from bx.api.app import create_app
    return TestClient(create_app())


def login(c, email):
    c.cookies.clear()
    r = c.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return c


H = {"X-BX-CSRF": "1"}


def test_health_and_unauthenticated(app_client):
    c = app_client
    c.cookies.clear()
    assert c.get("/api/health").json()["status"] == "ok"
    assert c.get("/api/me").status_code == 401
    assert c.get("/api/w/binary/fronts").status_code == 401


def test_login_cookie_flags_and_no_token_in_body(app_client):
    c = app_client
    c.cookies.clear()
    r = c.post("/api/auth/login", json={"email": "diretor@binaryxz.com", "password": PW})
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=strict" in sc
    assert "token" not in r.text.lower()
    assert r.headers["cache-control"] == "no-store"


def test_login_throttle(app_client):
    c = app_client
    c.cookies.clear()
    codes = [c.post("/api/auth/login", json={"email": "analista@binaryxz.com", "password": "errada-errada-1"}).status_code
             for _ in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429
    # mesmo com a senha certa, segue bloqueado na janela
    assert c.post("/api/auth/login", json={"email": "analista@binaryxz.com", "password": PW}).status_code == 429


def test_csrf_required_on_mutation(app_client):
    c = login(app_client, "diretor@binaryxz.com")
    body = {"scope": "channel", "value": "whatsapp", "reason": "teste"}
    assert c.post("/api/w/binary/kill-switches", json=body).status_code == 403
    assert c.post("/api/w/binary/kill-switches", json=body, headers=H).status_code == 201


def test_workspace_isolation_core_cannot_read_binary(app_client):
    c = login(app_client, "core@corebr.io")
    for path in ("fronts", "accounts", "catalog", "overview", "plays", "kill-switches"):
        assert c.get(f"/api/w/binary/{path}").status_code == 404, path
    assert c.get("/api/w/core/fronts").status_code == 200
    me = c.get("/api/me").json()
    assert [w["slug"] for w in me["workspaces"]] == ["core"]


def test_twelve_fronts_and_ireland_without_fronts(app_client):
    c = login(app_client, "diretor@binaryxz.com")
    fr = c.get("/api/w/binary/fronts").json()["fronts"]
    assert len(fr) == 12
    states = {(f["product"]["code"], f["market"]["code"]): f["state"] for f in fr}
    assert states[("fintech", "br")] == "principal" and states[("ai", "de")] == "principal"
    assert all(f["authorized_daily_volume"] == 0 for f in fr)
    assert not any(f["market"]["code"] == "ie" for f in fr)


def test_volume_requires_full_readiness_and_is_audited(app_client):
    c = login(app_client, "diretor@binaryxz.com")
    f = next(x for x in c.get("/api/w/binary/fronts").json()["fronts"] if x["product"]["code"] == "fintech" and x["market"]["code"] == "br")
    url = f"/api/w/binary/fronts/{f['id']}"
    assert c.patch(url, json={"authorized_daily_volume": 100}, headers=H).status_code == 409
    from bx.db.models import READINESS
    r = c.patch(url, json={"readiness": {k: True for k in READINESS}, "authorized_daily_volume": 100}, headers=H)
    assert r.status_code == 200 and r.json()["authorized_daily_volume"] == 100
    r = c.patch(url, json={"state": "pausada"}, headers=H)
    assert r.json()["authorized_daily_volume"] == 0
    ev = c.get("/api/w/binary/audit").json()["items"]
    assert sum(e["action"] == "front.update" for e in ev) >= 2


def test_analyst_cannot_write(app_client):
    c = login(app_client, "leitor@binaryxz.com")
    assert c.get("/api/w/binary/fronts").status_code == 200
    assert c.post("/api/w/binary/kill-switches", json={"scope": "channel", "value": "x", "reason": "abc"}, headers=H).status_code == 403
    assert c.post("/api/w/binary/plays/rotina_diaria/run", headers=H).status_code == 403
    assert c.get("/api/w/binary/audit").status_code == 403


def test_kill_switch_release_audited(app_client):
    c = login(app_client, "diretor@binaryxz.com")
    r = c.post("/api/w/binary/kill-switches", json={"scope": "workspace", "value": "binary", "reason": "parada geral"}, headers=H)
    kid = r.json()["id"]
    assert c.post(f"/api/w/binary/kill-switches/{kid}/release", headers=H).status_code == 200
    acts = [e["action"] for e in c.get("/api/w/binary/audit").json()["items"]]
    assert "killswitch.on" in acts and "killswitch.off" in acts


def test_catalog_claims_need_evidence(app_client):
    c = login(app_client, "diretor@binaryxz.com")
    items = c.get("/api/w/binary/catalog").json()["items"]
    assert items and all(i["status"] == "pending_approval" for i in items)
    claimed = next(i for i in items if i["claims"])
    url = f"/api/w/binary/catalog/{claimed['id']}/decision"
    assert c.post(url, json={"decision": "approve"}, headers=H).status_code == 422
    r = c.post(url, json={"decision": "approve", "comment": "evidência: contrato X, página Y"}, headers=H)
    assert r.status_code == 200 and r.json()["status"] == "approved"


def test_play_run_via_api_is_read_only_and_busy_safe(app_client):
    c = login(app_client, "diretor@binaryxz.com")
    r = c.post("/api/w/binary/plays/rotina_diaria/run", headers=H)
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["status"] in ("ok", "partial")
    names = [s["step"] for s in run["steps"]]
    assert names[0].startswith("Ingestão") and run["steps"][0]["status"] == "skipped"
    hist = c.get("/api/w/binary/plays").json()["items"]
    assert hist and hist[0]["id"] == run["id"]


def test_ingest_idempotent(app_client):
    from sqlalchemy import func, select
    from bx.db.models import Message, Person, Workspace
    from bx.db.session import factory
    from bx.ingest.normalize import ingest_chatwoot
    convs = [{"id": 501, "status": "open", "labels": ["lead"], "inbox_id": 1, "meta": {"sender": {
        "id": 77, "name": "Maria Teste", "phone_number": "+44 7700 900123", "email": "maria@example.com"}},
        "messages": [
            {"id": 9001, "message_type": 0, "content": "oi", "created_at": 1766200000, "sender_type": "Contact"},
            {"id": 9002, "message_type": 1, "content": "olá!", "created_at": 1766200060, "sender_type": "User"},
            {"id": 9003, "message_type": 1, "content": "nota", "private": True, "created_at": 1766200070},
            {"id": 9004, "message_type": 2, "content": "atribuída", "created_at": 1766200080}]}]
    with factory()() as db:
        ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
        r1 = ingest_chatwoot(db, ws, convs)
        r2 = ingest_chatwoot(db, ws, convs)
        db.commit()
        assert r1.conversations_new == 1 and r2.conversations_new == 0
        n_msg = db.scalar(select(func.count()).select_from(Message).where(Message.workspace_id == ws.id))
        n_p = db.scalar(select(func.count()).select_from(Person).where(Person.workspace_id == ws.id))
        assert n_msg == 2 and n_p == 1
    c = login(app_client, "core@corebr.io")
    assert c.get("/api/w/core/accounts").json()["total"] == 0


class FakePolimata:
    calls: list = []

    def call(self, tool, args=None):
        FakePolimata.calls.append((tool, args))
        return f"{tool}: ok"


def test_polimata_off_then_dry_run_then_on(app_client):
    import bx.api.ai as ai
    ai._client_factory = FakePolimata
    FakePolimata.calls.clear()
    try:
        c = login(app_client, "diretor@binaryxz.com")
        ov = c.get("/api/w/binary/ai/factory").json()
        assert ov["mode"] == "off" and ov["reachable"] is True
        body = {"arguments": {"ideia": "IA de vendas fintech UK"}, "reason": "teste"}
        assert c.post("/api/w/binary/ai/tools/criar_ia", json=body, headers=H).status_code == 409
        assert ("criar_ia", body["arguments"]) not in FakePolimata.calls
        c.patch("/api/w/binary/integrations/polimata", json={"mode": "dry_run", "reason": "homologação"}, headers=H)
        r = c.post("/api/w/binary/ai/tools/criar_ia", json=body, headers=H).json()
        assert r["simulated"] is True and ("criar_ia", body["arguments"]) not in FakePolimata.calls
        c.patch("/api/w/binary/integrations/polimata", json={"mode": "on", "reason": "liberado pelo diretor"}, headers=H)
        r = c.post("/api/w/binary/ai/tools/criar_ia", json=body, headers=H).json()
        assert r == {"simulated": False, "tool": "criar_ia", "result": "criar_ia: ok"}
        acts = [e["action"] for e in c.get("/api/w/binary/audit").json()["items"]]
        assert {"ai.denied", "ai.simulated", "ai.called", "integration.mode"} <= set(acts)
        # o leitor não age
        c = login(app_client, "leitor@binaryxz.com")
        assert c.post("/api/w/binary/ai/tools/rodar", json={"arguments": {}, "reason": "x y"}, headers=H).status_code == 403
        # demo não liga integração
        c = login(app_client, "diretor@binaryxz.com")
    finally:
        ai._client_factory = None


def test_password_change_revokes_other_sessions(app_client):
    from fastapi.testclient import TestClient
    other = TestClient(app_client.app)
    login(other, "core@corebr.io")
    c = login(app_client, "core@corebr.io")
    assert c.post("/api/auth/password", json={"current": "errada-errada-9", "new": "nova-senha-forte-1"}, headers=H).status_code == 403
    assert c.post("/api/auth/password", json={"current": PW, "new": "curta"}, headers=H).status_code == 422
    assert c.post("/api/auth/password", json={"current": PW, "new": "nova-senha-forte-1"}, headers=H).status_code == 200
    assert c.get("/api/me").status_code == 200          # sessão atual segue
    assert other.get("/api/me").status_code == 401      # outras sessões caem
    c.cookies.clear()
    assert c.post("/api/auth/login", json={"email": "core@corebr.io", "password": "nova-senha-forte-1"}).status_code == 200
