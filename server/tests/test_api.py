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
        create_user(db, "core2@corebr.io", "Core 2", PW, {"core": "director"})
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


class FakeFetcher:
    pages = {}

    def get(self, url, headers=None):
        from bx.radar.collector import FetchResult
        if "gdeltproject" in url:
            import json
            return FetchResult(200, json.dumps({"articles": self.pages.get("gdelt", [])}), None, url)
        t = self.pages.get(url)
        return FetchResult(200, t, None, url) if t is not None else FetchResult(503, None, "HTTP 503", url)


def test_radar_gaps_seeded_and_honest(app_client):
    c = login(app_client, "leitor@binaryxz.com")
    r = c.get("/api/w/binary/radar").json()
    assert r["counts"]["tracked"] >= 60 and r["counts"]["suggested"] >= 40
    names = {x["name"]: x for x in r["competitors"]}
    for n in ("Idez", "Matera", "Hiperbanco", "Paytime", "Pagme", "Crie seu banco", "Mettabanking"):
        assert names[n]["status"] == "tracked" and names[n]["priority"] is True, n
    assert names["Hiperbanco"]["pricing"]["setup_brl"] == 78900
    assert set(names["Significa"]["products"]) == {"fintech", "tech_ops"}
    # Fintech OS: nível preenchido com evidência; licença é a maior lacuna; sem evidência fica "a avaliar"
    f = c.get("/api/w/binary/radar?product=fintech").json()
    lic = next(g for g in f["gaps"] if g["key"] == "fin_license")
    assert lic["our_level"] == 1 and lic["gap"] == 2 and "parceiros autorizados" in lic["our_evidence"]
    assert {"QI Tech", "Dock"} <= {a["competitor"] for a in lic["ahead"]}
    cards = next(g for g in f["gaps"] if g["key"] == "fin_cards")    # quem só cobra cartão empata; a Dock é referência
    assert cards["gap"] == 1 and [a["competitor"] for a in cards["ahead"]] == ["Dock"]
    assert any(g["key"] == "fin_escrow" for g in f["unassessed"])     # escrow: sem evidência nossa
    assert names["Idez"]["instagram"] == "https://www.instagram.com/idezdigital/"
    assert "Mestres da Web" in names and names["Mestres da Web"]["status"] == "tracked"
    assert r["self"]["pricing"]["setup_brl"] == 30000
    assert all(x["product"] == "fintech" for x in f["capabilities"])
    assert all("fintech" in x["products"] for x in f["competitors"])
    # AI OS tem níveis com evidência: lacunas reais aparecem, preço público (3) não
    a = c.get("/api/w/binary/radar?product=ai").json()
    keys = [g["key"] for g in a["gaps"]]
    assert "ai_agents" in keys and "ai_price" not in keys
    assert {"ai_onprem", "ai_eu"} <= {g["key"] for g in a["unassessed"]}
    # sistema comercial: lacunas honestas
    sp = [g["key"] for g in c.get("/api/w/binary/radar?product=sales_platform").json()["gaps"]]
    assert "sp_send_email" in sp and "sp_experiments" not in sp and "sp_governance" not in sp
    # Core não enxerga o radar da Binary
    assert login(app_client, "core2@corebr.io").get("/api/w/core/radar").json()["competitors"] == []


def test_radar_monitoring_flow(app_client):
    import bx.api.radar as radar
    radar._fetcher_factory = FakeFetcher
    radar._sleep = lambda s: None
    FakeFetcher.pages = {}
    try:
        c = login(app_client, "leitor@binaryxz.com")
        bad = c.post("/api/w/binary/radar/competitors", json={"name": "Interno", "website": "http://127.0.0.1/"}, headers=H)
        assert bad.status_code == 422
        r = c.post("/api/w/binary/radar/competitors", json={"name": "Rival BR", "website": "https://rival.example.com/",
                                                            "status": "suggested", "products": ["retail"]}, headers=H)
        assert r.status_code == 201, r.text
        cid = r.json()["id"]
        assert c.post(f"/api/w/binary/radar/competitors/{cid}/check", headers=H).status_code == 409  # sugerido não coleta
        assert c.patch(f"/api/w/binary/radar/competitors/{cid}", json={"status": "tracked"}, headers=H).status_code == 200
        src = c.post(f"/api/w/binary/radar/competitors/{cid}/sources",
                     json={"kind": "pricing", "url": "https://rival.example.com/precos"}, headers=H)
        assert src.status_code == 201
        FakeFetcher.pages = {"https://rival.example.com/": "Rival\nCRM com WhatsApp",
                             "https://rival.example.com/precos": "Pro R$ 199"}
        res = c.post(f"/api/w/binary/radar/competitors/{cid}/check", headers=H).json()["results"]
        assert sorted(x["status"] for x in res) == ["first", "first", "unchanged"]  # site, preços, notícias
        FakeFetcher.pages["https://rival.example.com/precos"] = "Pro R$ 249\nNovo: agente de voz"
        res = c.post(f"/api/w/binary/radar/competitors/{cid}/check", headers=H).json()["results"]
        assert sorted(x["status"] for x in res) == ["changed", "unchanged", "unchanged"]
        feed = c.get("/api/w/binary/radar/feed?kind=site").json()["items"]
        assert feed[0]["competitor"] == "Rival BR" and "+Novo: agente de voz" in feed[0]["diff"]
        # nível do concorrente: analista pode, com evidência
        put = c.put(f"/api/w/binary/radar/competitors/{cid}/capabilities/ret_pos",
                    json={"level": 2, "evidence": "Página de preços cita agente de voz"}, headers=H)
        assert put.status_code == 200
        gap = next(g for g in c.get("/api/w/binary/radar?product=retail").json()["unassessed"] if g["key"] == "ret_pos")
        assert any(a["competitor"] == "Rival BR" for a in gap["ahead"])
        # nosso nível: analista não pode se autopromover
        assert c.put("/api/w/binary/radar/capabilities/ret_pos", json={"our_level": 3, "our_evidence": "confia"},
                     headers=H).status_code == 403
        d = login(app_client, "diretor@binaryxz.com")
        assert d.put("/api/w/binary/radar/capabilities/ret_pos", json={"our_level": 1, "our_evidence": "PDV em piloto"},
                     headers=H).status_code == 200
        g = next(g for g in d.get("/api/w/binary/radar?product=retail").json()["gaps"] if g["key"] == "ret_pos")
        assert g["gap"] == 2 and g["ahead"][0]["level"] == 3 and any(a["competitor"] == "Rival BR" for a in g["ahead"])
        c = login(app_client, "leitor@binaryxz.com")
        # isolamento: outro workspace não acessa o concorrente
        core = login(app_client, "core2@corebr.io")
        assert core.post(f"/api/w/core/radar/competitors/{cid}/check", headers=H).status_code in (403, 404)
        assert core.get(f"/api/w/binary/radar").status_code == 404
        # IA do radar: off -> sem resumo; dry_run -> registra sem chamar; on -> chama
        calls = []
        radar._summarizer_factory = lambda: (lambda n, k, p, diff: calls.append(n) or "Subiu o preço do Pro.")
        d = login(app_client, "diretor@binaryxz.com")
        FakeFetcher.pages["https://rival.example.com/precos"] = "Pro R$ 299"
        d.post(f"/api/w/binary/radar/competitors/{cid}/check", headers=H)
        assert d.get("/api/w/binary/radar/feed?kind=site").json()["items"][0]["summary"] is None and calls == []
        d.patch("/api/w/binary/integrations/radar_ai", json={"mode": "dry_run", "reason": "homologação"}, headers=H)
        FakeFetcher.pages["https://rival.example.com/precos"] = "Pro R$ 349"
        d.post(f"/api/w/binary/radar/competitors/{cid}/check", headers=H)
        assert d.get("/api/w/binary/radar/feed?kind=site").json()["items"][0]["summary"].startswith("[dry_run]") and calls == []
        d.patch("/api/w/binary/integrations/radar_ai", json={"mode": "on", "reason": "liberado"}, headers=H)
        FakeFetcher.pages["https://rival.example.com/precos"] = "Pro R$ 399"
        d.post(f"/api/w/binary/radar/competitors/{cid}/check", headers=H)
        it = d.get("/api/w/binary/radar/feed?kind=site").json()["items"][0]
        assert it["summary"] == "Subiu o preço do Pro." and calls == ["Rival BR"]
        d.patch("/api/w/binary/integrations/radar_ai", json={"mode": "off", "reason": "fim do teste"}, headers=H)
        d = login(app_client, "diretor@binaryxz.com")
        audit = d.get("/api/w/binary/audit").json()
        acts = [e["action"] for e in audit.get("items", audit if isinstance(audit, list) else [])]
        assert "radar.check" in acts and "radar.capability.set" in acts
    finally:
        radar._fetcher_factory = None
        radar._summarizer_factory = None
        radar._sleep = None


def test_radar_register_monitor_analyze_and_remove(app_client):
    import bx.api.radar as radar
    radar._fetcher_factory, radar._sleep = FakeFetcher, (lambda s: None)
    try:
        c = login(app_client, "leitor@binaryxz.com")
        assert c.post("/api/w/binary/radar/competitors", json={"name": "Novo Rival", "instagram": "https://x.com/a"},
                      headers=H).status_code == 422
        r = c.post("/api/w/binary/radar/competitors", json={"name": "Novo Rival", "website": "https://novo.example.com/",
                                                            "instagram": "@novorival", "products": ["fintech"]}, headers=H)
        assert r.status_code == 201, r.text
        cid = r.json()["id"]
        kinds = sorted(s["kind"] for s in r.json()["sources"])
        assert kinds == ["homepage", "instagram", "news"]
        FakeFetcher.pages = {"https://novo.example.com/": "Novo Rival\nConta PJ grátis",
                             "gdelt": [{"url": "https://jornal.example/a", "title": "Novo Rival capta R$ 50 mi",
                                        "domain": "jornal.example", "seendate": "20261227T120000Z", "language": "Portuguese"}]}
        res = {x["status"] for x in c.post(f"/api/w/binary/radar/competitors/{cid}/check", headers=H).json()["results"]}
        assert "changed" in res and "error" in res  # notícia nova; Instagram sem configuração = erro explícito
        news = c.get(f"/api/w/binary/radar/feed?kind=news&competitor={cid}").json()["items"]
        assert news[0]["title"] == "Novo Rival capta R$ 50 mi" and news[0]["outlet"] == "jornal.example"
        # repetir não duplica
        c.post(f"/api/w/binary/radar/competitors/{cid}/check", headers=H)
        assert len(c.get(f"/api/w/binary/radar/feed?kind=news&competitor={cid}").json()["items"]) == 1
        st = c.get("/api/w/binary/radar/status").json()
        assert st["instagram_configured"] is False and st["cadence_minutes"]["news"] == 30
        # análise: off -> só comparação de dados
        d = login(app_client, "diretor@binaryxz.com")
        ov = d.get("/api/w/binary/radar").json()
        me = ov["self"]
        assert me["name"] == "Binary XZ" and all(x["name"] != "Binary XZ" for x in ov["competitors"])
        d.patch(f"/api/w/binary/radar/competitors/{me['id']}", json={"pricing": {"setup_brl": 30000}}, headers=H)
        d.patch(f"/api/w/binary/radar/competitors/{cid}", json={"pricing": {"setup_brl": 20000}}, headers=H)
        a = d.post(f"/api/w/binary/radar/competitors/{cid}/analysis", headers=H).json()
        assert a["mode"] == "off" and a["narrative"] is None
        setup = next(p for p in a["comparison"]["pricing"] if p["item"] == "setup_brl")
        assert setup["verdict"] == "Binary pior"
        assert any(p["key"] == "fin_account" and p["verdict"] == "sem dado" for p in a["comparison"]["product"])
        assert a["comparison"]["recent"][0]["title"] == "Novo Rival capta R$ 50 mi"
        assert "gb" in a["comparison"]["markets"]["binary_active"]
        # on -> narrativa da IA, só com os dados enviados
        sent = {}
        radar._analyst_factory = lambda sc: ((lambda system, user: sent.update(u=user) or "1. Resumo: setup mais caro."), "on")
        a = d.post(f"/api/w/binary/radar/competitors/{cid}/analysis", headers=H).json()
        assert a["narrative"].startswith("1. Resumo") and "Novo Rival capta" in sent["u"]
        det = d.get(f"/api/w/binary/radar/competitors/{cid}").json()
        assert det["analysis"]["id"] == a["id"] and any(f["type"] == "news" for f in det["feed"])
        # remover = arquivar; Binary não pode ser removida
        assert d.delete(f"/api/w/binary/radar/competitors/{me['id']}", headers=H).status_code == 409
        assert d.delete(f"/api/w/binary/radar/competitors/{cid}", headers=H).json()["status"] == "archived"
        det = d.get(f"/api/w/binary/radar/competitors/{cid}").json()
        assert det["status"] == "archived" and not any(s["active"] for s in det["sources"])
        assert c.post(f"/api/w/binary/radar/competitors/{cid}/check", headers=H).status_code == 409
        # cadastrar de novo um removido reativa (mesmo id, histórico mantido)
        again = d.post("/api/w/binary/radar/competitors", json={"name": "novo rival", "products": ["fintech"]}, headers=H)
        assert again.status_code in (200, 201) and again.json()["id"] == cid and again.json()["status"] == "tracked"
        assert any(s["active"] for s in d.get(f"/api/w/binary/radar/competitors/{cid}").json()["sources"])
        d.delete(f"/api/w/binary/radar/competitors/{cid}", headers=H)
    finally:
        radar._fetcher_factory = radar._analyst_factory = radar._sleep = None


def test_radar_scheduler_single_instance(app_client):
    from bx.db.session import factory
    from bx.radar import scheduler
    from sqlalchemy import text
    with factory()() as other, factory()() as db:
        lock = other.connection()
        assert lock.execute(text("select pg_try_advisory_lock(:k)"), {"k": scheduler.LOCK_KEY}).scalar()
        assert scheduler.run_cycle(db, fetcher=FakeFetcher(), limit=0) is None   # outra instância segura o lock
        lock.execute(text("select pg_advisory_unlock(:k)"), {"k": scheduler.LOCK_KEY})
        other.commit()
        st = scheduler.run_cycle(db, fetcher=FakeFetcher(), limit=0)
        assert st is not None and st["sources"] == 0


FABRICA_SCHEMA = """
CREATE TABLE empresas (slug TEXT PRIMARY KEY, data TEXT NOT NULL, criado TEXT NOT NULL);
CREATE TABLE contas (ig_user_id TEXT PRIMARY KEY, empresa TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE videos (id TEXT PRIMARY KEY, empresa TEXT NOT NULL, status TEXT NOT NULL, data TEXT NOT NULL,
  criado TEXT NOT NULL, atualizado TEXT NOT NULL, publicado_em TEXT);
CREATE TABLE metricas (media_id TEXT, t_horas INTEGER, video_id TEXT, data TEXT NOT NULL, PRIMARY KEY (media_id, t_horas));
CREATE TABLE eventos (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, empresa TEXT, video_id TEXT,
  nivel TEXT NOT NULL, msg TEXT NOT NULL);
CREATE TABLE config (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
"""


def _fabrica_fake(tmp: Path) -> Path:
    import json
    import sqlite3
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (tmp / "midia" / "v1").mkdir(parents=True)
    (tmp / "midia" / "v1" / "final.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
    (tmp.parent / "fora.png").write_bytes(b"x")
    c = sqlite3.connect(tmp / "fabrica.sqlite")
    c.executescript(FABRICA_SCHEMA)
    for slug, nome in [("binaryxz-br", "Binary XZ BR"), ("binaryxz-yt", "Binary YouTube"), ("core-pt", "Core")]:
        c.execute("INSERT INTO empresas VALUES (?,?,?)", (slug, json.dumps({"slug": slug, "nome": nome, "idioma": "pt-BR",
                                                                            "autonomia": "L2", "posts_por_dia": 1}), now))
    c.execute("INSERT INTO contas VALUES ('1789', 'binaryxz-br', '{}')")
    vids = [
        ("v1", "binaryxz-br", "aguardando_aprovacao", {"pauta": {"tema": "Máquina Cripto"}, "roteiro": {
            "titulo": "Máquina Cripto", "legenda": "Receba em Pix e liquide em USDT", "hashtags": ["fintech"]},
            "factcheck": {"aprovado": True}, "artefato": {"mp4": str(tmp / "midia" / "v1" / "final.mp4"),
                                                          "capa": str(tmp.parent / "fora.png"), "duracao_s": 31.5}}, None),
        ("v2", "binaryxz-br", "publicado", {"pauta": {"tema": "Multi-moeda"}, "publicacao": {
            "media_id": "m2", "permalink": "https://www.instagram.com/reel/abc/"}}, now),
        ("v3", "core-pt", "aguardando_aprovacao", {"pauta": {"tema": "LLC em Wyoming"}}, None),
        ("v4", "binaryxz-br", "render", {"pauta": {"tema": "Binary Start"}}, None),
    ]
    for vid, emp, st, doc, pub in vids:
        c.execute("INSERT INTO videos VALUES (?,?,?,?,?,?,?)", (vid, emp, st, json.dumps(doc), now, now, pub))
    c.execute("INSERT INTO metricas VALUES ('m2', 24, 'v2', ?)", (json.dumps({"reach": 1200, "plays": 3400, "saves": 9}),))
    c.commit()
    c.close()
    return tmp


def test_social_queue_approval_and_isolation(app_client, tmp_path):
    import sqlite3
    import bx.api.social as social
    from bx.social.fabrica import Fabrica
    social._fabrica_factory = lambda: None
    try:
        d = login(app_client, "diretor@binaryxz.com")
        off = d.get("/api/w/binary/social").json()
        assert off["disponivel"] is False and off["modo"] == "off"
        data = _fabrica_fake(tmp_path / "data")
        social._fabrica_factory = lambda: Fabrica(data)
        s = d.get("/api/w/binary/social").json()
        assert [m["slug"] for m in s["marcas"]] == ["binaryxz-br", "binaryxz-yt"]       # Core fica fora
        br = s["marcas"][0]
        assert br["conta_conectada"] and br["status"]["aguardando_aprovacao"] == 1 and br["publicados_7d"] == 1
        assert [p["id"] for p in s["aguardando"]] == ["v1"] and s["pode_aprovar"] is True
        assert s["recentes"][0]["metricas"]["plays"] == 3400
        assert d.get("/api/w/binary/social/posts/v3").status_code == 404                 # post da Core
        assert d.get("/api/w/binary/social/posts/v1/midia/video").status_code == 200
        assert d.get("/api/w/binary/social/posts/v1/midia/capa").status_code == 404      # fora de FABRICA_DATA
        # decisões: off recusa; dry_run só audita; on grava na fábrica
        assert d.post("/api/w/binary/social/posts/v1/decisao", json={"aprovar": True}, headers=H).status_code == 409
        d.patch("/api/w/binary/integrations/social", json={"mode": "dry_run", "reason": "homologação"}, headers=H)
        r = d.post("/api/w/binary/social/posts/v1/decisao", json={"aprovar": True}, headers=H).json()
        assert r["dry_run"] is True and d.get("/api/w/binary/social/posts/v1").json()["status"] == "aguardando_aprovacao"
        assert d.post("/api/w/binary/social/posts/v1/decisao", json={"aprovar": False}, headers=H).status_code == 422
        d.patch("/api/w/binary/integrations/social", json={"mode": "on", "reason": "liberado"}, headers=H)
        a = login(app_client, "leitor@binaryxz.com")
        assert a.post("/api/w/binary/social/posts/v1/decisao", json={"aprovar": True}, headers=H).status_code == 403
        d = login(app_client, "diretor@binaryxz.com")
        r = d.post("/api/w/binary/social/posts/v1/decisao", json={"aprovar": True}, headers=H)
        assert r.status_code == 200 and r.json()["status"] == "aprovado"
        assert d.post("/api/w/binary/social/posts/v1/decisao", json={"aprovar": True}, headers=H).status_code == 409
        row = sqlite3.connect(data / "fabrica.sqlite").execute("SELECT status, data FROM videos WHERE id='v1'").fetchone()
        assert row[0] == "aprovado" and '"por": "diretor@binaryxz.com (painel BX)"' in row[1]
        det = d.get("/api/w/binary/social/posts/v1").json()
        assert det["eventos"][0]["msg"].startswith("aprovado por diretor@binaryxz.com")
        log = d.get("/api/w/binary/audit").json()["items"]
        assert {"social.approve", "social.approve.dry_run"} <= {e["action"] for e in log}
        # Core vê só a própria marca e não aprova sem a integração ligada no workspace dela
        k = login(app_client, "core2@corebr.io")
        cs = k.get("/api/w/core/social").json()
        assert [m["slug"] for m in cs["marcas"]] == ["core-pt"] and [p["id"] for p in cs["aguardando"]] == ["v3"]
        assert k.post("/api/w/core/social/posts/v3/decisao", json={"aprovar": True}, headers=H).status_code == 409
        d = login(app_client, "diretor@binaryxz.com")
        d.patch("/api/w/binary/integrations/social", json={"mode": "off", "reason": "fim do teste"}, headers=H)
    finally:
        social._fabrica_factory = None


LEADS_CSV = """cnpj,razao_social,nome_fantasia,cnae_fiscal_principal,cnae_fiscal_secundaria,data_inicio_atividade,capital_social,uf,municipio,ddd_1,telefone_1,ddd_2,telefone_2,correio_eletronico,nome_decisor,documento_decisor,qualificacao_socio,data_entrada_sociedade
11111111000111,PAGFACIL SOLUCOES DE PAGAMENTO LTDA,PAGFACIL,6619302,"7490104,6209100",20200101,250000,SP,7107,11,87654321,,,contato@pagfacil.com.br,MARIA ADMIN,***654321**,49,20210101
22222222000122,PADARIA DO ZE LTDA,PADARIA,1091101,,20200101,50000,MG,4123,31,33334444,,,,,,,
33333333000133,XYZ FINTECH LTDA,,6201501,,20190101,20000,RJ,6001,21,999999999,,,optout@xyz.com,ANA,***1**,65,20190101
"""


def test_prospect_import_enrich_approve_flow(app_client):
    import bx.api.prospect as P
    from bx.db.models import Suppression, Workspace
    from bx.db.session import factory
    from bx.policy.suppression import key_hash
    from sqlalchemy import select
    with factory()() as db:
        ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
        db.add(Suppression(workspace_id=ws.id, channel="*", key_hash=key_hash("optout@xyz.com"), key_hint="•xyz.com",
                           reason="opt-out", source="teste"))
        db.commit()
    d = login(app_client, "diretor@binaryxz.com")
    ov = d.get("/api/w/binary/prospect").json()
    assert ov["modo"] == "off" and ov["peso_total"] == 23 and ov["icp"]["limiar"] == 0.35
    r = d.post("/api/w/binary/prospect/importar", files={"arquivo": ("leads.csv", LEADS_CSV, "text/csv")}, headers=H)
    assert r.status_code == 200, r.text
    st = r.json()["stats"]
    assert st["linhas_arquivo"] == 3 and st["fora_do_icp"] == 1 and st["novos"] == 2 and st["suprimidos"] == 1
    itens = d.get("/api/w/binary/prospect/leads").json()["itens"]
    pag = next(i for i in itens if i["cnpj"].startswith("1111"))
    xyz = next(i for i in itens if i["cnpj"].startswith("3333"))
    assert pag["telefone"] == "+5511987654321" and pag["stage"] == "validado" and pag["decisor"] == "MARIA ADMIN"
    assert xyz["suprimido"] and xyz["score"] == 0 and pag["score"] > 0
    full = d.get(f"/api/w/binary/prospect/leads/{pag['id']}").json()
    assert full["telefones"][0]["nove_adicionado"] and "87654321" not in str(full["telefones"][0]["bruto"])
    assert any("aderência CNAE" in x for x in full["score_reasons"])
    # enriquecimento: off → nada; dry_run → só diz o que faria; on → busca com fonte
    assert d.post("/api/w/binary/prospect/enriquecer", json={}, headers=H).json()["enriquecidos"] == 0
    d.patch("/api/w/binary/integrations/prospect", json={"mode": "dry_run", "reason": "homologação"}, headers=H)
    dr = d.post("/api/w/binary/prospect/enriquecer", json={}, headers=H).json()
    assert dr["modo"] == "dry_run" and dr["pendentes"] == 1 and dr["enriquecidos"] == 0   # suprimido fica fora
    d.patch("/api/w/binary/integrations/prospect", json={"mode": "on", "reason": "teste"}, headers=H)
    P._search_factory = lambda: (lambda q: [{"titulo": "PagFacil", "url": "https://pagfacil.com.br/", "resumo": "PagFacil"}])
    try:
        on = d.post("/api/w/binary/prospect/enriquecer", json={}, headers=H).json()
    finally:
        P._search_factory = None
    assert on["enriquecidos"] == 1
    full = d.get(f"/api/w/binary/prospect/leads/{pag['id']}").json()
    assert full["stage"] == "enriquecido" and full["enrichment"]["site_oficial"] == "https://pagfacil.com.br"
    # suprimido não vira conta; descartar exige motivo; aprovar cria Conta + Pessoa e mapa de identidade
    assert d.post(f"/api/w/binary/prospect/leads/{xyz['id']}/decisao", json={"acao": "aprovar"}, headers=H).status_code == 409
    assert d.post(f"/api/w/binary/prospect/leads/{xyz['id']}/decisao", json={"acao": "descartar"}, headers=H).status_code == 422
    ap = d.post(f"/api/w/binary/prospect/leads/{pag['id']}/decisao", json={"acao": "aprovar"}, headers=H).json()
    assert ap["stage"] == "aprovado" and ap["account_id"]
    conta = d.get(f"/api/w/binary/accounts/{ap['account_id']}").json()
    assert conta["account"]["name"] == "PAGFACIL" and {p["persona"] for p in conta["people"]} == {"decisor", "empresa"}
    csv_out = d.get("/api/w/binary/prospect/exportar.csv").text
    assert csv_out.splitlines()[0].startswith("nome,primeiro_nome,telefone") and "5511987654321" in csv_out
    # isolamento e permissões
    k = login(app_client, "core2@corebr.io")
    assert k.get(f"/api/w/binary/prospect/leads/{pag['id']}").status_code in (403, 404)
    assert k.get("/api/w/core/prospect/leads").json()["total"] == 0
    a = login(app_client, "leitor@binaryxz.com")
    assert a.get("/api/w/binary/prospect/leads").status_code == 200
    d = login(app_client, "diretor@binaryxz.com")
    log = {e["action"] for e in d.get("/api/w/binary/audit").json()["items"]}
    assert {"prospect.importar", "prospect.enriquecer", "prospect.aprovar", "prospect.exportar"} <= log
    assert d.delete(f"/api/w/binary/prospect/leads/{xyz['id']}", headers=H).json()["ok"]


SNAP = {"generated_at": "2026-12-27T10:00:00+00:00", "source": "https://chat.example", "window_days": 30,
        "accounts": [{"id": 2, "name": "Binary XZ"}, {"id": 9, "name": "Core"}],
        "inboxes": [{"account_id": 2, "account": "Binary XZ", "id": 107, "name": "NewSales3", "channel": "Whatsapp",
                     "janela": {"conversas_ativas": 1, "sem_resposta_nossa": 6}},
                    {"account_id": 9, "account": "Core", "id": 112, "name": "Core BR", "channel": "Whatsapp"}],
        "openings": [], "labels": {"2": {"ligar": 1}, "9": {}}, "stages": {}, "calls": {"2": {"ligar": 1}},
        "meta_numbers": [{"inbox_id": 112, "inbox": "Core BR", "quality_rating": "RED"}], "meta_templates": [],
        "conversations": [
            {"account_id": 2, "inbox_id": 107, "id": 501, "contato": "Lead Binary", "classes": {"pergunta": 1},
             "sem_resposta_nossa": True, "iniciada_por": "contato", "ultima_atividade": 10, "labels": ["ligar"],
             "historico": [{"t": 1, "de": "contato", "texto": "quanto custa o fintech os?", "classe": "pergunta"}]},
            {"account_id": 9, "inbox_id": 112, "id": 777, "contato": "Escritório Core", "classes": {"optout": 1},
             "historico": [{"t": 1, "de": "contato", "texto": "SAIR", "classe": "optout"}]}]}


def test_scanner_import_isolation_and_live_gate(app_client):
    import json as _json
    import bx.api.scanner as SC
    d = login(app_client, "diretor@binaryxz.com")
    assert d.get("/api/w/binary/scanner").json()["snapshot"] is None
    up = d.post("/api/w/binary/scanner/importar", files={"arquivo": ("s.json", _json.dumps(SNAP), "application/json")}, headers=H)
    assert up.status_code == 200 and list(up.json()["gravados"]) == ["binary"]      # parte da Core não entra pela Binary
    ov = d.get("/api/w/binary/scanner").json()["snapshot"]
    assert [a["id"] for a in ov["accounts"]] == [2] and ov["meta_numbers"] == [] and ov["conversas"] == 1
    assert any("esperando resposta" in f["texto"] for f in ov["findings"])
    lst = d.get("/api/w/binary/scanner/conversas?sem_resposta=true").json()
    assert lst["total"] == 1 and lst["itens"][0]["ultima"].startswith("quanto custa")
    c = d.get("/api/w/binary/scanner/conversas/2/501").json()
    assert c["deep_link"].endswith("/app/accounts/2/conversations/501") and c["historico"][0]["classe"] == "pergunta"
    assert d.get("/api/w/binary/scanner/conversas/9/777").status_code == 404
    assert d.post("/api/w/binary/scanner/importar", files={"arquivo": ("x.json", "{}", "application/json")}, headers=H).status_code == 422
    # leitor (analyst) lê; não importa; Core não vê a Binary
    a = login(app_client, "leitor@binaryxz.com")
    assert a.get("/api/w/binary/scanner").status_code == 200
    assert a.post("/api/w/binary/scanner/importar", files={"arquivo": ("s.json", "{}", "application/json")}, headers=H).status_code == 403
    k = login(app_client, "core2@corebr.io")
    assert k.get("/api/w/core/scanner").json()["snapshot"] is None
    up = k.post("/api/w/core/scanner/importar", files={"arquivo": ("s.json", _json.dumps(SNAP), "application/json")}, headers=H)
    core = k.get("/api/w/core/scanner").json()["snapshot"]
    assert list(up.json()["gravados"]) == ["core"] and core["meta_numbers"][0]["quality_rating"] == "RED"
    assert any("RED" in f["texto"] for f in core["findings"])
    # varredura ao vivo: off recusa; on com runner falso grava
    d = login(app_client, "diretor@binaryxz.com")
    assert d.post("/api/w/binary/scanner/rodar", headers=H).status_code == 409
    d.patch("/api/w/binary/integrations/scanner", json={"mode": "on", "reason": "leitura"}, headers=H)
    SC._runner = lambda base, token, dias: SNAP | {"generated_at": "2026-12-28T10:00:00+00:00"}
    try:
        assert d.post("/api/w/binary/scanner/rodar?dias=7", headers=H).json()["iniciado"]
    finally:
        SC._runner = None
    assert d.get("/api/w/binary/scanner").json()["snapshot"]["generated_at"].startswith("2026-12-28")
    rot = d.get("/api/w/binary/rotinas").json()
    ids = {r["id"] for r in rot["rotinas"]}
    assert "binary_manha_sdr" in ids and "core_disparo_manha" not in ids and rot["requisitos"]
    assert "core_disparo_manha" in {r["id"] for r in login(app_client, "core2@corebr.io").get("/api/w/core/rotinas").json()["rotinas"]}


class FakePlat:
    model = "fake"

    def __init__(self, texto="Oi! Posso te mandar a proposta do Fintech OS com dois horários para conversarmos?"):
        self.texto, self.chamadas = texto, []

    def chat(self, system, user, max_tokens=900):
        self.chamadas.append(user)
        return self.texto

    def buscar(self, cid, q, k=5):
        return []

    def colecao(self, nome, desc=""):
        return "col-1"

    def subir_texto(self, cid, nome, texto):
        return {"ok": True}


def test_executor_metas_planos_outbox_tokens_e_analise(app_client):
    import json as _json
    from datetime import datetime, timezone
    import bx.api.executor as EX
    from bx.db.session import factory
    from bx.executor.service import tick
    d = login(app_client, "diretor@binaryxz.com")
    v = d.get("/api/w/binary/executor").json()
    ids = {a["id"] for a in v["atuacoes"]}
    assert {"binary_sdr_whatsapp", "europa_whatsapp", "voz_ligacoes", "social_selling", "social_conteudo"} <= ids
    assert not ids & {"core_outbound", "core_lista"} and v["modo"] == "off"
    sdr = next(a for a in v["atuacoes"] if a["id"] == "binary_sdr_whatsapp")
    assert sdr["plano"]["versao"] == 1 and sdr["plano"]["autor_tipo"] == "seed"
    assert any(c["nome"] == "BX_BINARY_PLAT_KEY" and c["configurada"] is False for c in sdr["credenciais"])
    apr = d.get("/api/w/binary/executor/aprendizados?atuacao=binary_sdr_whatsapp").json()["itens"]
    assert any(l["tipo"] == "regra_dono" for l in apr)
    # metas configuráveis
    r = d.post("/api/w/binary/executor/metas", json={"atuacao": "binary_sdr_whatsapp", "metrica": "agendamentos", "alvo": 5}, headers=H)
    assert r.status_code == 200
    m = {x["metrica"]: x for x in d.get("/api/w/binary/executor/metas?atuacao=binary_sdr_whatsapp").json()["binary_sdr_whatsapp"]}
    assert m["agendamentos"]["alvo"] == 5 and m["agendamentos"]["status"] == "sem_dado"
    assert d.post("/api/w/binary/executor/metas", json={"atuacao": "core_outbound", "metrica": "x_y", "alvo": 1}, headers=H).status_code == 422
    # tokens de agente: mostrado uma vez, só no workspace dele
    tk = d.post("/api/w/binary/executor/tokens", json={"nome": "claude-opus", "perms": ["executor.read", "executor.propose", "executor.report"]}, headers=H).json()
    assert tk["token"].startswith("bxa_")
    assert all("token" not in t for t in d.get("/api/w/binary/executor/tokens").json()["itens"])
    A = {"Authorization": f"Bearer {tk['token']}"}
    app_client.cookies.clear()
    assert app_client.get("/api/w/core/executor", headers=A).status_code == 404
    assert app_client.get("/api/w/binary/executor/tokens", headers=A).status_code == 403  # rota só de pessoa
    assert app_client.post("/api/w/binary/executor/tokens", headers={"Authorization": "Bearer bxa_falso"}, json={}).status_code == 401
    # Claude propõe: teto recusado; válido vira proposto; só humano aprova
    plano = _json.loads(_json.dumps(sdr["plano"]["tarefas"]))
    plano[3]["quantidade"] = 999
    r = app_client.post("/api/w/binary/executor/planos", headers=A, json={"atuacao": "binary_sdr_whatsapp", "racional": "subir rascunhos", "tarefas": plano})
    assert r.status_code == 422 and "teto" in r.json()["detail"]
    plano[3]["quantidade"] = 60
    plano.append({"id": "video", "tipo": "video_opus", "quantidade": 1, "agenda": {"dias": "1-5", "horarios": ["08:30"]}})
    r = app_client.post("/api/w/binary/executor/planos", headers=A, json={"atuacao": "binary_sdr_whatsapp",
                        "racional": "6 esperando no scanner; dobrar rascunhos por hora", "tarefas": plano})
    assert r.status_code == 200 and r.json()["status"] == "proposto" and r.json()["autor_tipo"] == "claude"
    pid = r.json()["id"]
    assert app_client.post(f"/api/w/binary/executor/planos/{pid}/decisao", headers=A, json={"aprovar": True}).status_code == 403
    d = login(app_client, "diretor@binaryxz.com")
    assert d.post(f"/api/w/binary/executor/planos/{pid}/decisao", json={"aprovar": True}, headers=H).json()["status"] == "ativo"
    hist = {p["versao"]: p["status"] for p in d.get("/api/w/binary/executor/planos?atuacao=binary_sdr_whatsapp").json()["itens"]}
    assert hist == {1: "substituido", 2: "ativo"}
    # off recusa rodar; dry_run mede sem chamar IA nem criar outbox
    assert d.post("/api/w/binary/executor/rodar", json={"atuacao": "binary_sdr_whatsapp", "tarefa": "medir"}, headers=H).status_code == 409
    d.patch("/api/w/binary/integrations/executor", json={"mode": "dry_run", "reason": "homologação"}, headers=H)
    d.post("/api/w/binary/scanner/importar", files={"arquivo": ("s.json", _json.dumps(SNAP), "application/json")}, headers=H)
    r = d.post("/api/w/binary/executor/rodar", json={"atuacao": "binary_sdr_whatsapp", "tarefa": "medir"}, headers=H).json()
    assert r["status"] == "executada" and r["resultado"]["medidas"]["esperando_resposta"] == 6
    m = {x["metrica"]: x for x in d.get("/api/w/binary/executor/metas?atuacao=binary_sdr_whatsapp").json()["binary_sdr_whatsapp"]}
    assert m["esperando_resposta"]["status"] == "fora" and m["esperando_resposta"]["fonte"] == "scanner"
    r = d.post("/api/w/binary/executor/rodar", json={"atuacao": "binary_sdr_whatsapp", "tarefa": "outras_caixas"}, headers=H).json()
    assert r["status"] == "simulada" and r["resultado"]["candidatas"] == 1
    assert d.get("/api/w/binary/executor/outbox").json()["itens"] == []
    # on: Binary plat rascunha → outbox aguardando aprovação; texto proibido é descartado
    d.patch("/api/w/binary/integrations/executor", json={"mode": "on", "reason": "teste"}, headers=H)
    EX._plat_factory = lambda: FakePlat("Olá! Vimos seu interesse no Fintech OS")
    try:
        r = d.post("/api/w/binary/executor/rodar", json={"atuacao": "binary_sdr_whatsapp", "tarefa": "outras_caixas"}, headers=H).json()
        assert r["resultado"]["bloqueados_por_regra"] == 1 and r["resultado"]["rascunhos"] == 0
        fake = FakePlat()
        EX._plat_factory = lambda: fake
        r = d.post("/api/w/binary/executor/rodar", json={"atuacao": "binary_sdr_whatsapp", "tarefa": "outras_caixas"}, headers=H).json()
    finally:
        EX._plat_factory = None
    assert r["resultado"]["rascunhos"] == 1 and "quanto custa" in fake.chamadas[0]
    acao = d.get("/api/w/binary/executor/outbox").json()["itens"][0]
    assert acao["status"] == "aguardando_aprovacao" and acao["risco"] == "R2" and acao["destino_ref"] == "chatwoot:2/501"
    assert d.post(f"/api/w/binary/executor/outbox/{acao['id']}/decisao", json={"aprovar": False}, headers=H).status_code == 422
    assert d.post(f"/api/w/binary/executor/outbox/{acao['id']}/decisao", json={"aprovar": True, "texto": "Recebemos sua solicitação!"}, headers=H).status_code == 422
    assert d.post(f"/api/w/binary/executor/outbox/{acao['id']}/decisao", json={"aprovar": True}, headers=H).json()["status"] == "aprovado"
    # o agente que tem a ferramenta pega e relata
    app_client.cookies.clear()
    peg = app_client.post("/api/w/binary/executor/outbox/pegar?atuacao=binary_sdr_whatsapp", headers=A).json()["itens"]
    assert len(peg) == 1 and peg[0]["status"] == "em_envio"
    assert app_client.post("/api/w/binary/executor/outbox/pegar?atuacao=binary_sdr_whatsapp", headers=A).json()["itens"] == []
    assert app_client.post(f"/api/w/binary/executor/outbox/{acao['id']}/resultado", headers=A,
                           json={"enviado": True, "desfecho": "respondeu"}).json()["status"] == "enviado"
    assert app_client.post("/api/w/binary/executor/leituras", headers=A, json={"atuacao": "binary_sdr_whatsapp", "metrica": "agendamentos", "valor": 2}).status_code == 200
    assert app_client.post("/api/w/binary/executor/leituras", headers=A, json={"atuacao": "binary_sdr_whatsapp", "metrica": "x_y", "valor": 1, "fonte": "scanner"}).status_code == 422
    # pacote de análise para a sessão Claude: sem telefone, com placar, plano e outbox
    an = app_client.get("/api/w/binary/executor/analise", headers=A).json()
    assert "+55" not in _json.dumps(an) and an["como_propor"]["rota"].endswith("/executor/planos")
    sdr = next(a for a in an["atuacoes"] if a["id"] == "binary_sdr_whatsapp")
    assert sdr["plano_ativo"]["versao"] == 2 and sdr["outbox"].get("enviado") == 1
    assert next(x for x in sdr["placar"] if x["metrica"] == "agendamentos")["valor"] == 2
    # heartbeat: segunda 09:30 em São Paulo roda as tarefas devidas uma vez só
    seg = datetime(2027, 1, 4, 12, 34, tzinfo=timezone.utc)  # 09:34 → medir (09:30) e aprender (09:33)
    with factory()() as db:
        r1 = tick(db, seg, lambda: FakePlat())
    with factory()() as db:
        r2 = tick(db, seg, lambda: FakePlat())
    with factory()() as db:
        tick(db, datetime(2027, 1, 4, 13, 2, tzinfo=timezone.utc), lambda: FakePlat())  # 10:02 → rodada horária das 10:00
    assert r1["tarefas"] >= 2 and r2["tarefas"] == 0
    d = login(app_client, "diretor@binaryxz.com")
    runs = d.get("/api/w/binary/executor/execucoes?atuacao=binary_sdr_whatsapp").json()["itens"]
    assert {"medir", "aprender", "outras_caixas"} <= {r["tarefa"] for r in runs if r["slot"].startswith("2027-01-04")}
    # vídeo só pela sessão Opus; ela conclui
    v = d.post("/api/w/binary/executor/rodar", json={"atuacao": "binary_sdr_whatsapp", "tarefa": "video"}, headers=H).json()
    assert v["status"] == "aguardando_opus"
    app_client.cookies.clear()
    assert app_client.post(f"/api/w/binary/executor/execucoes/{v['id']}/concluir", headers=A, json={"resultado": {"videos": 1}}).json()["ok"]
    # kill switch da atuação para na hora; Core não vê nada da Binary
    d = login(app_client, "diretor@binaryxz.com")
    d.post("/api/w/binary/kill-switches", json={"scope": "integration", "value": "exec:binary_sdr_whatsapp", "reason": "teste"}, headers=H)
    assert d.post("/api/w/binary/executor/rodar", json={"atuacao": "binary_sdr_whatsapp", "tarefa": "medir"}, headers=H).status_code == 409
    k = login(app_client, "core2@corebr.io")
    kv = k.get("/api/w/core/executor").json()
    assert {a["id"] for a in kv["atuacoes"]} == {"core_outbound", "core_lista", "core_conteudo"} and kv["outbox"] == {}
    assert k.get("/api/w/binary/executor/outbox").status_code == 404
    log = {e["action"] for e in login(app_client, "diretor@binaryxz.com").get("/api/w/binary/audit").json()["items"]}
    assert {"executor.plano_proposto", "executor.plano_aprovado", "executor.token_criado", "executor.outbox_aprovado", "executor.meta"} <= log


class FakeOrq:
    """Binary plat falsa para a orquestradora: devolve JSON com ações (uma inválida de propósito)."""
    model = "fake"

    def __init__(self):
        self.chamadas, self.prompts = [], []

    def chat(self, system, user, max_tokens=900, model=None):
        self.chamadas.append((system, user))
        return "```json\n" + _json_dump({"resposta": "A abertura v1 responde 40%; subo a meta e registro o aprendizado.", "acoes": [
            {"tipo": "meta", "metrica": "reunioes", "alvo": 5, "direcao": "min", "periodo": "dia", "motivo": "histórico"},
            {"tipo": "aprendizado", "tipo_aprendizado": "funcionou", "texto": "Abertura curta com produto e tempo converte mais"},
            {"tipo": "mensagem_teste", "etapa": "abertura", "texto": "Vimos seu interesse no Fintech OS"},
            {"tipo": "ia_prompt", "papel": "sdr", "prompt": "Você é o SDR do Fintech OS. Use a abertura v1 e ofereça dois horários.", "motivo": "teste"},
            {"tipo": "plano", "atuacao": "binary_sdr_whatsapp", "tarefas": [{"id": "x", "tipo": "rascunhar_respostas", "quantidade": 9999,
                                                                            "agenda": {"dias": "1-5", "horarios": ["09:00"]}}]},
            {"tipo": "radar_adicionar", "nome": "Concorrente Teste", "site": "https://exemplo.com"},
        ]}) + "\n```"

    def salvar_prompt(self, nome, conteudo, descricao="", colecoes=None, pid=None):
        self.prompts.append((nome, pid))
        return pid or "prompt-1"


def _json_dump(d):
    import json as _j
    return _j.dumps(d, ensure_ascii=False)


def test_verticais_importacao_versoes_metas_orquestracao_e_instrucoes(app_client):
    import io
    import zipfile
    import bx.api.ai as AI
    import bx.api.verticais as VA
    from bx.db.session import factory
    from bx.executor.service import tick
    d = login(app_client, "diretor@binaryxz.com")
    L = d.get("/api/w/binary/verticais").json()
    codes = [v["code"] for v in L["verticais"]]
    assert codes[:4] == ["fintech", "agro", "retail", "ai"] and "core" not in codes
    det = d.get("/api/w/binary/verticais/fintech").json()
    assert det["vertical"]["produto"]["nome"] == "Binary Fintech OS" and det["ias"]["sdr"][0]["versao"] == 1
    assert det["rotina"]["versao"] == 1 and "binary_sdr_whatsapp" in det["planos"]
    assert any(i["texto"].startswith("Não existe mais Wati") for i in det["instrucoes"])
    assert {m["metrica"] for m in det["metas"]} >= {"reunioes", "taxa_resposta"}
    # Core não enxerga verticais da Binary e vice-versa
    login(app_client, "core2@corebr.io")
    assert [v["code"] for v in app_client.get("/api/w/core/verticais").json()["verticais"]] == ["core"]
    assert app_client.get("/api/w/core/verticais/fintech").status_code == 404
    d = login(app_client, "diretor@binaryxz.com")
    # importação: 25 conversas com a abertura A (respondem 10), 25 com a B (respondem 2), uma com SAIR
    arquivos = {}
    for i in range(50):
        ab = "Olá {n}, aqui é a Aline da Binary XZ. Posso te mostrar o Fintech OS em 15 min?" if i < 25 else "Oi {n}! Temos uma solução incrível para você."
        linhas = [f"0{1 + i % 9}/12/2026 09:3{i % 10} - Binary XZ: " + ab.format(n=f"Pessoa{i}")]
        if (i < 25 and i % 5 < 2) or i in (25, 26):
            linhas.append(f"0{1 + i % 9}/12/2026 10:00 - Pessoa{i}: " + ("pode sim, vamos agendar" if i != 26 else "sair"))
        if i == 0:
            linhas.append("01/12/2026 10:05 - Binary XZ: Reunião marcada amanhã 10h meet.google.com/x")
        arquivos[f"Conversa do WhatsApp com Pessoa{i}.txt"] = "\n".join(linhas) + "\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, t in arquivos.items():
            z.writestr(n, t)
    r = d.post("/api/w/binary/verticais/fintech/importar", files=[("arquivos", ("historico.zip", buf.getvalue(), "application/zip")),
                                                                    ("arquivos", ("placar.csv", b"data,disparos,reunioes\n2026-12-01,400,3\n", "text/csv"))],
               data={"meus_nomes": "Binary XZ"}, headers=H)
    assert r.status_code == 200, r.text
    imp_ = r.json()
    assert imp_["conversas_novas"] == 50 and imp_["versoes"] == 2 and imp_["leituras_planilha"] == 2
    # reimportar o mesmo arquivo não duplica
    r2 = d.post("/api/w/binary/verticais/fintech/importar", files=[("arquivos", ("historico.zip", buf.getvalue(), "application/zip"))],
                data={"meus_nomes": "Binary XZ"}, headers=H).json()
    assert r2["conversas_novas"] == 0 and r2["conversas_atualizadas"] == 50
    vers = d.get("/api/w/binary/verticais/fintech/versoes").json()["etapas"]["abertura"]
    assert [(x["versao"], x["enviadas"], x["respostas"]) for x in vers] == [(1, 25, 10), (2, 25, 2)]
    assert vers[0]["taxa_resposta"] == 0.4 and vers[1]["delta_resposta"] == -0.32 and vers[1]["optout"] == 1
    apr = d.get("/api/w/binary/verticais/fintech/aprendizados").json()["itens"]
    venc = next(l for l in apr if l["tipo"] == "mensagem_vencedora")
    assert venc["evidencia"]["versao"] == 1 and venc["evidencia"]["taxa_resposta"] == 0.4
    assert any(l["tipo"] == "mensagem_fraca" and l["evidencia"]["versao"] == 2 for l in apr)
    met = d.get("/api/w/binary/verticais/fintech").json()["metricas"]
    assert met["historico"]["conversas"] == 50
    # chats importados, com telefone mascarado e abertura ligada à versão
    cv = d.get("/api/w/binary/verticais/fintech/conversas?fonte=importadas&resultado=converteu").json()
    assert cv["total"] == 1
    um = d.get(f"/api/w/binary/verticais/fintech/conversas/importada/{cv['itens'][0]['id']}").json()
    assert um["converteu"] and um["abertura"]["versao"] == 1
    # metas configuráveis por vertical
    assert d.post("/api/w/binary/verticais/fintech/metas", json={"metrica": "conversoes", "alvo": 2, "periodo": "semana"}, headers=H).status_code == 200
    assert login(app_client, "leitor@binaryxz.com").post("/api/w/binary/verticais/fintech/metas", json={"metrica": "x_y", "alvo": 1}, headers=H).status_code == 403
    d = login(app_client, "diretor@binaryxz.com")
    # rotina reescrita vira versão; IA com prompt novo; Opus só no vídeo
    assert d.put("/api/w/binary/verticais/fintech/rotina", json={"texto": "# Rotina nova\n- 9h abrir", "motivo": "teste"}, headers=H).json()["versao"] == 2
    assert d.post("/api/w/binary/verticais/fintech/ias/sdr", json={"prompt": "Prompt novo do SDR com bastante texto", "motor": "opus"}, headers=H).status_code == 422
    # orquestração: sem chave → 503; com plat falsa → ações validadas
    VA._plat_factory = None
    assert d.post("/api/w/binary/verticais/fintech/orquestrar", json={"prompt": "o que melhorar?"}, headers=H).status_code == 503
    fp = FakeOrq()
    VA._plat_factory = lambda: fp
    try:
        o = d.post("/api/w/binary/verticais/fintech/orquestrar", json={"prompt": "o que melhorar?"}, headers=H).json()
        assert "40%" in o["resposta"] and len(o["acoes"]) == 6
        val = {a["tipo"]: a for a in o["acoes"]}
        assert val["meta"]["valido"] and val["aprendizado"]["valido"] and val["ia_prompt"]["valido"]
        assert not val["mensagem_teste"]["valido"] and not val["plano"]["valido"]   # texto proibido; acima do teto
        assert "+55" not in fp.chamadas[0][1] and "LEITURA DA VERTICAL" in fp.chamadas[0][1]
        # analista não aplica; diretor aplica só as válidas
        res = d.post(f"/api/w/binary/verticais/fintech/orquestracoes/{o['id']}/aplicar", json={}, headers=H).json()
        ok = {o["acoes"][x["indice"]]["tipo"]: x["ok"] for x in res["resultados"]}
        assert ok == {"meta": True, "aprendizado": True, "mensagem_teste": False, "ia_prompt": True, "plano": False, "radar_adicionar": True}
        det = d.get("/api/w/binary/verticais/fintech").json()
        assert next(m for m in det["metas"] if m["metrica"] == "reunioes")["alvo"] == 5 and det["ias"]["sdr"][0]["versao"] == 2
        assert any(x["nome"] == "Concorrente Teste" for x in d.get("/api/w/binary/verticais/fintech/radar").json()["itens"])
        # publicar o prompt na Binary plat
        assert d.post("/api/w/binary/verticais/fintech/ias/sdr/publicar", headers=H).json()["prompt_id"] == "prompt-1"
        # instrução registrada pela sessão Opus (token de agente) e processada pelo heartbeat com o executor ligado
        tk = d.post("/api/w/binary/executor/tokens", json={"nome": "opus-instr", "perms": ["executor.read", "executor.propose"]}, headers=H).json()
        A = {"Authorization": f"Bearer {tk['token']}"}
        app_client.cookies.clear()
        assert app_client.get("/api/w/binary/verticais/fintech/contexto", headers=A).json()["vertical"]["code"] == "fintech"
        i = app_client.post("/api/w/binary/instrucoes", json={"texto": "Priorize a abertura v1 no Fintech", "vertical": "fintech"}, headers=A).json()
        assert i["origem"] == "opus" and i["status"] == "pendente"
        assert app_client.post("/api/w/binary/verticais/fintech/orquestrar", json={"prompt": "o que fazer?", "alvo": "polimata"}, headers=A).status_code == 403
        d = login(app_client, "diretor@binaryxz.com")
        d.patch("/api/w/binary/integrations/executor", json={"mode": "on", "reason": "teste"}, headers=H)
        d.put("/api/w/binary/executor/config", json={"autonomia_claude": "aplicar"}, headers=H)
        from datetime import datetime, timezone
        with factory()() as db:
            tick(db, datetime(2027, 1, 2, 3, 0, tzinfo=timezone.utc), plat_factory=lambda: fp)   # sábado de madrugada: só instruções
        ins = {x["id"]: x for x in d.get("/api/w/binary/instrucoes").json()["itens"]}
        assert ins[i["id"]]["status"] == "processada" and ins[i["id"]]["orquestracao_id"]
        o2 = next(x for x in d.get("/api/w/binary/verticais/fintech").json()["orquestracoes"] if x["id"] == ins[i["id"]]["orquestracao_id"])
        aplicadas = {a["tipo"] for a in o2["acoes"] if a.get("aplicada")}
        assert aplicadas == {"aprendizado", "ia_prompt"}   # baixo risco entra sozinho; meta e radar esperam o dono
        # treino na Forja pelo Polímata (modo dry_run → simulado)
        class FakePoli:
            def call(self, tool, args):
                return "ok"
        AI._client_factory = lambda: FakePoli()
        d.patch("/api/w/binary/integrations/polimata", json={"mode": "dry_run", "reason": "teste"}, headers=H)
        t = d.post("/api/w/binary/verticais/fintech/ias/sdr/treinar", headers=H).json()
        assert t["simulado"] is True and t["treino"].startswith("bx-binary-fintech-sdr-v")
    finally:
        VA._plat_factory = None
        AI._client_factory = None
        d.patch("/api/w/binary/integrations/executor", json={"mode": "off", "reason": "fim"}, headers=H)
        d.put("/api/w/binary/executor/config", json={"autonomia_claude": "propor"}, headers=H)
    # logs da vertical
    lg = d.get("/api/w/binary/verticais/fintech/logs").json()
    assert any(e["acao"] == "vertical.importacao" for e in lg["eventos"])



def test_pacote_de_conhecimento_aplica_e_e_idempotente(app_client):
    c = app_client
    pac = {"versao": "teste", "verticais": {
        "core": {"produto": {"nome": "Core teste", "proposta": "parceria de teste com 1% ao mês"},
                 "metas": [["minutas", 3, "dia", "min", "minutas", "teste"]],
                 "aprendizados": [["funcionou", "Variante com valor em reais rendeu mais no teste", {"enviadas": 100, "taxa_resposta": 0.05}]],
                 "leituras": {"2026-12-24": {"minutas": 6}},
                 "placar": {"dia": "2026-12-25", "variantes": {
                     "adv": [{"id": "adv_x", "env": 400, "pos": 30, "neg": 2, "txt": "texto A com R$ 2.150", "ativo": True},
                             {"id": "adv_y", "env": 300, "pos": 3, "neg": 1, "txt": "texto B genérico", "ativo": False}]}}},
        "fintech": {"caixas": [{"conta": 1, "caixa": 999}]}},
        "instrucoes": [{"workspace": "core", "vertical": "core", "texto": "Regra de teste da Core"},
                       {"workspace": "binary", "vertical": None, "texto": "Regra de teste da Binary"}]}
    login(c, "leitor@binaryxz.com")
    assert c.post("/api/w/binary/verticais/pacote", json=pac, headers=H).status_code == 403   # analista não aplica
    login(c, "core2@corebr.io")
    r = c.post("/api/w/core/verticais/pacote", json=pac, headers=H).json()
    assert r["produto"] == 1 and r["metas"] == 1 and r["aprendizados"] == 1 and r["variantes"] == 2 and r["instrucoes"] == 1
    assert r["ignoradas"] == ["fintech"]   # vertical de outro workspace não é tocada
    v = c.get("/api/w/core/verticais/core").json()
    assert v["vertical"]["produto"]["nome"] == "Core teste" and any(m["metrica"] == "minutas" for m in v["metas"])
    vers = c.get("/api/w/core/verticais/core/versoes").json()["etapas"]["abertura_adv"]
    assert [(x["enviadas"], x["positivas"], x["status"]) for x in vers] == [(400, 30, "ativa"), (300, 3, "arquivada")]
    ins = [i["texto"] for i in c.get("/api/w/core/instrucoes").json()["itens"]]
    assert "Regra de teste da Core" in ins and "Regra de teste da Binary" not in ins
    r2 = c.post("/api/w/core/verticais/pacote", json=pac, headers=H).json()
    assert (r2["produto"], r2["metas"], r2["aprendizados"], r2["instrucoes"]) == (0, 0, 0, 0)
    assert len(c.get("/api/w/core/verticais/core/versoes").json()["etapas"]["abertura_adv"]) == 2
    assert c.post("/api/w/core/verticais/pacote", json={"verticais": {"core": {"metas": [["x", 1, "ano", "min", "", ""]]}}},
                  headers=H).status_code == 422


def test_reset_admin_uma_vez_por_codigo(app_client):
    from bx.auth.core import reset_admin
    from bx.db.session import factory
    from bx.seed import create_user
    c = app_client
    with factory()() as db:
        create_user(db, "reset@binaryxz.com", "Reset", PW, {"binary": "admin"})
        db.commit()
    login(c, "reset@binaryxz.com")
    assert c.get("/api/me").status_code == 200
    with factory()() as db:
        assert reset_admin(db, "reset@binaryxz.com", "curto") is None
        nova = reset_admin(db, "reset@binaryxz.com", "codigo-2026-12-28")
        assert nova and nova != PW
        assert reset_admin(db, "reset@binaryxz.com", "codigo-2026-12-28") is None   # mesmo código não reseta de novo
        assert reset_admin(db, "ninguem@binaryxz.com", "outro-codigo-1") is None
        db.commit()
    assert c.get("/api/me").status_code == 401   # sessão antiga encerrada
    assert c.post("/api/auth/login", json={"email": "reset@binaryxz.com", "password": PW}, headers=H).status_code == 401
    assert c.post("/api/auth/login", json={"email": "reset@binaryxz.com", "password": nova}, headers=H).status_code == 200


def test_definir_senha_com_codigo_uma_vez(app_client, monkeypatch):
    import hashlib
    from datetime import datetime, timedelta, timezone
    from bx.auth import codigo_unico as cu
    from bx.db.session import factory
    from bx.seed import create_user
    c = app_client
    with factory()() as db:
        create_user(db, "dono@binaryxz.com", "Dono", PW, {"binary": "admin"})
        db.commit()
    login(c, "dono@binaryxz.com")
    monkeypatch.setenv("BX_ADMIN_EMAIL", "dono@binaryxz.com")
    monkeypatch.setattr(cu, "HASH", hashlib.sha256(b"ABCD2345").hexdigest())
    futuro = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()

    def manda(cod, senha="minha-senha-nova-1"):
        return c.post("/api/auth/definir-senha", json={"codigo": cod, "senha": senha}, headers=H).status_code
    monkeypatch.setattr(cu, "VENCE", "2020-01-01T00:00:00+00:00")
    assert manda("ABCD-2345") == 403                                   # vencido
    monkeypatch.setattr(cu, "VENCE", futuro)
    assert manda("ERRADO") == 403 and manda("") == 403 and manda("ABCD-2345", "curta") == 422
    assert c.get("/api/me").status_code == 200                         # nada mudou até aqui
    assert manda(" abcd-2345 ") == 200
    assert c.get("/api/me").status_code == 401                         # sessões antigas encerradas
    assert manda("ABCD-2345", "outra-senha-longa") == 403              # uma vez só
    assert c.post("/api/auth/login", json={"email": "dono@binaryxz.com", "password": "minha-senha-nova-1"}, headers=H).status_code == 200


def test_cofre_so_superadmin_e_nunca_devolve_segredo(app_client, tmp_path, monkeypatch):
    monkeypatch.setenv("BX_COFRE", str(tmp_path / "cofre.json"))
    monkeypatch.delenv("BX_BINARY_PLAT_KEY", raising=False)
    from bx import cofre
    from bx.db.session import factory
    from bx.seed import create_user
    c = app_client
    with factory()() as db:
        create_user(db, "super@binaryxz.com", "Super", PW, {"binary": "admin"}, superadmin=True)
        db.commit()
    login(c, "diretor@binaryxz.com")
    assert c.get("/api/cofre").status_code == 403
    login(c, "super@binaryxz.com")
    r = c.put("/api/cofre/binary_plat_key", json={"valor": "chave-de-teste-123"}, headers=H)
    assert r.status_code == 200 and "chave-de-teste-123" not in r.text
    assert c.put("/api/cofre/polimata_url", json={"valor": "http://x"}, headers=H).status_code == 422
    c.put("/api/cofre/polimata_url", json={"valor": "https://exemplo.test/rpc"}, headers=H)
    itens = {i["nome"]: i for i in c.get("/api/cofre").json()["itens"]}
    assert itens["binary_plat_key"]["definido"] and "valor" not in itens["binary_plat_key"]
    assert itens["polimata_url"]["valor"] == "https://exemplo.test/rpc"
    assert cofre.get("binary_plat_key") == "chave-de-teste-123"
    assert oct((tmp_path / "cofre.json").stat().st_mode)[-3:] == "600"
    c.put("/api/cofre/binary_plat_key", json={"valor": ""}, headers=H)
    assert cofre.get("binary_plat_key") is None



def test_reunioes_so_a_partir_da_data(app_client):
    from datetime import date
    from sqlalchemy import select
    from bx import atendimento as r
    from bx.db.models import Workspace
    from bx.db.session import factory
    c = app_client
    login(c, "diretor@binaryxz.com")
    assert c.put("/api/w/binary/executor/config", json={"reunioes_a_partir": "2027-01-04"}, headers=H).status_code == 200
    assert c.put("/api/w/binary/executor/config", json={"reunioes_a_partir": "04/01"}, headers=H).status_code == 422
    hoje = date(2026, 12, 28)
    with factory()() as db:
        ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
        assert "04/01/2027" in r.regra(db, ws, hoje) and r.regra(db, ws, date(2027, 1, 4)) == ""
        assert r.cita_data_antes(db, ws, "Que tal dia 30/12 às 10h?", hoje)
        assert r.cita_data_antes(db, ws, "Posso dia 2 de janeiro?", hoje)
        assert not r.cita_data_antes(db, ws, "Que tal 05/01 às 10h?", hoje)
        assert not r.cita_data_antes(db, ws, "A partir de 4 de janeiro de 2027 tenho agenda.", hoje)
        assert not r.cita_data_antes(db, ws, "Fechamos em 15/11/2026 com 40% de economia.", hoje)
        assert not r.cita_data_antes(db, ws, "Dia 30/12 às 10h?", date(2027, 1, 5))
    assert c.put("/api/w/binary/executor/config", json={"reunioes_a_partir": ""}, headers=H).status_code == 200


def test_verticais_com_paises_numa_tela(app_client):
    c = app_client
    login(c, "diretor@binaryxz.com")
    d = c.get("/api/w/binary/verticais/fintech").json()
    cods = [p["codigo"] for p in d["paises"]]
    assert cods[:4] == ["BR", "GB", "IE", "DE"]
    br = d["paises"][0]
    assert any(f["id"] == "binary_sdr_whatsapp" for f in br["frentes"]) and {"conta": 2, "caixa": 111} in br["caixas"]
    assert d["paises"][1]["compartilha_leituras_com"] == ["IE", "DE"]
    novos = d["vertical"]["paises"] + [{"codigo": "pt", "nome": "Portugal", "atuacoes": ["email_vendas"], "caixas": []}]
    r = c.patch("/api/w/binary/verticais/fintech", json={"paises": novos}, headers=H)
    assert r.status_code == 200 and r.json()["paises"][-1]["codigo"] == "PT"
    assert c.patch("/api/w/binary/verticais/fintech", json={"paises": [{"codigo": "X", "nome": "y"}]}, headers=H).status_code == 422
    assert c.patch("/api/w/binary/verticais/fintech", json={"paises": [{"codigo": "BR", "nome": "Brasil", "atuacoes": ["core_outbound"]}]},
                   headers=H).status_code == 422
    c.patch("/api/w/binary/verticais/fintech", json={"paises": d["vertical"]["paises"]}, headers=H)


def test_ia_geral_usa_ferramentas_com_trava(app_client):
    from types import SimpleNamespace as NS
    from bx import ia_geral
    c = app_client

    class Bloco(NS):
        def model_dump(self, exclude_none=True):
            return {k: v for k, v in vars(self).items() if v is not None}

    roteiro = [
        NS(stop_reason="tool_use", content=[
            Bloco(type="tool_use", id="t1", name="panorama", input={}),
            Bloco(type="tool_use", id="t2", name="definir_modo", input={"integracao": "chatwoot", "modo": "on", "motivo": "x"}),
            Bloco(type="tool_use", id="t3", name="criar_meta", input={"vertical": "fintech", "metrica": "reunioes", "alvo": 5,
                                                                     "periodo": "semana", "direcao": "min"}),
            Bloco(type="tool_use", id="t4", name="registrar_instrucao", input={"vertical": "fintech", "texto": "Testar abertura com prova"})]),
        NS(stop_reason="end_turn", content=[Bloco(type="text", text="Fiz o panorama, criei a meta e registrei a instrução.")]),
    ]
    vistos = []

    class Msgs:
        def create(self, **kw):
            vistos.append(kw)
            return roteiro[len(vistos) - 1]
    ia_geral._client_factory = lambda: NS(beta=NS(messages=Msgs()))
    try:
        login(c, "leitor@binaryxz.com")
        assert c.post("/api/w/binary/ia-geral", json={"mensagem": "oi"}, headers=H).status_code == 403
        login(c, "diretor@binaryxz.com")
        r = c.post("/api/w/binary/ia-geral", json={"mensagem": "Como estamos? Cria meta de 5 reuniões/semana na fintech."}, headers=H)
        assert r.status_code == 200, r.text
        d = r.json()
        assert "registrei" in d["resposta"]
        ok = {a["ferramenta"]: a["ok"] for a in d["acoes"]}
        assert ok == {"panorama": True, "definir_modo": False, "criar_meta": True, "registrar_instrucao": True}
        assert vistos[0]["model"] == "claude-opus-5-5" and vistos[0]["thinking"] == {"type": "adaptive"}
        resultados = vistos[1]["messages"][2]["content"]
        assert any(x.get("is_error") and "off, dry_run ou shadow" in x["content"] for x in resultados)
        integ = {i["integration"]: i["mode"] for i in c.get("/api/w/binary/integrations").json()["items"]}
        assert integ["chatwoot"] != "on"
        conv = c.get(f"/api/w/binary/ia-geral/{d['id']}").json()
        assert [m["de"] for m in conv["mensagens"]] == ["user", "assistant"]
        metas = c.get("/api/w/binary/verticais/fintech").json()["metas"]
        assert any(m["metrica"] == "reunioes" and m["periodo"] == "semana" and m["alvo"] == 5 for m in metas)
    finally:
        ia_geral._client_factory = None


def test_cofre_importa_tokens_validos_de_handoff(app_client, tmp_path, monkeypatch):
    import io, zipfile
    from types import SimpleNamespace as NS
    from bx import cofre
    from bx.api import cofre as api_cofre
    from bx.db.session import factory
    from bx.seed import create_user
    monkeypatch.setenv("BX_COFRE", str(tmp_path / "cofre.json"))
    monkeypatch.delenv("BX_CHATWOOT_TOKEN", raising=False)
    monkeypatch.delenv("BX_CHATWOOT_TOKEN", raising=False)
    c = app_client
    with factory()() as db:
        create_user(db, "super2@binaryxz.com", "Super", PW, {"binary": "admin"}, superadmin=True)
        db.commit()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a/HANDOFF.md", "CHATWOOT_API_TOKEN=tokenvelhoinvalido123\nMETA_ACCESS_TOKEN: xxx_seu_token_aqui\n")
        z.writestr("b/.env", "CHATWOOT_API_TOKEN='tokenbomdochatwoot456'\nPOSTGRES_PASSWORD=naoimporta123456\n"
                   "APOLLO_API_KEY=apollo9chave8real7x\nSERPAPI_KEY=ver-no-cofre-seguro\nMETA_AD_ACCOUNT_ID=act_12345\n"
                   "WATI_API_TOKEN=nao9precisa8mais7wati\n")
    api_cofre._http_factory = lambda: NS(get=lambda url, headers, **kw: NS(status_code=200 if "tokenbom" in str(headers) else 401))
    try:
        login(c, "super2@binaryxz.com")
        r = c.post("/api/cofre/importar", files={"arquivo": ("pacote.zip", buf.getvalue(), "application/zip")}, headers=H)
        assert r.status_code == 200, r.text
        assert r.json()["resultado"] == {"chatwoot_token": {"encontrados": 2, "guardado": True, "testado": True},
                                         "apollo_key": {"encontrados": 1, "guardado": True, "testado": None},
                                         "meta_ad_account": {"encontrados": 1, "guardado": True, "testado": None}}
        assert "tokenbom" not in r.text and "naoimporta" not in r.text and "apollo9" not in r.text
        assert cofre.get("apollo_key") == "apollo9chave8real7x" and cofre.get("serpapi_key") is None
        assert cofre.get("chatwoot_token") == "tokenbomdochatwoot456"
    finally:
        api_cofre._http_factory = None


def test_ia_geral_agentica_grafico_aprovacao_anexo(app_client):
    import json as _json, re
    from types import SimpleNamespace as NS
    from bx import ia_geral
    from bx.executor.atuacoes import do_workspace
    c = app_client
    aid = do_workspace("binary")[0]["id"]

    class Bloco(NS):
        def model_dump(self, exclude_none=True):
            return {k: v for k, v in vars(self).items() if v is not None}

    vistos = []

    class Msgs:
        def create(self, **kw):
            vistos.append(kw)
            n = len(vistos)
            if n == 1:
                doc = next(b for b in kw["messages"][-1]["content"] if b.get("type") == "document")
                anexo = re.search(r"anexo_id=(\w+)", doc["source"]["data"]).group(1)
                return NS(stop_reason="tool_use", content=[
                    Bloco(type="tool_use", id="g", name="grafico", input={"titulo": "Resposta por país", "tipo": "barra", "unidade": "%",
                          "series": [{"nome": "resposta", "pontos": [{"x": "BR", "y": 5.7}, {"x": "GB", "y": 26}]}]}),
                    Bloco(type="tool_use", id="e", name="executores", input={}),
                    Bloco(type="tool_use", id="p1", name="propor", input={"acao": "trocar_modelo_executor",
                          "argumentos": {"atuacao": aid, "modelo": "bx-sdr-v2"}, "resumo": "modelo novo"}),
                    Bloco(type="tool_use", id="p2", name="propor", input={"acao": "aplicar_pacote",
                          "argumentos": {"anexo_id": anexo}, "resumo": "aplica o pacote"}),
                    Bloco(type="tool_use", id="p3", name="propor", input={"acao": "trocar_modelo_executor",
                          "argumentos": {"atuacao": "nao_existe", "modelo": "x"}, "resumo": "inválida"}),
                    Bloco(type="tool_use", id="pm", name="polimata", input={"ferramenta": "treinar_na_forja"})])
            if n == 2:
                return NS(stop_reason="end_turn", content=[Bloco(type="text", text="## Pronto\nDeixei 2 propostas.")])
            return NS(stop_reason="end_turn", content=[Bloco(type="text", text="Anotado.")])
    ia_geral._client_factory = lambda: NS(beta=NS(messages=Msgs()))
    pacote = {"versao": "t", "verticais": {"fintech": {"aprendizados": [["horario", "Não disparar no almoço (teste)", {"forca": "forte"}]]}}}
    try:
        login(c, "diretor@binaryxz.com")
        r = c.post("/api/w/binary/ia-geral/com-anexos", data={"mensagem": "analisa e aplica"},
                   files=[("arquivos", ("pacote.json", _json.dumps(pacote).encode(), "application/json"))], headers=H)
        assert r.status_code == 200, r.text
        d = r.json()
        ok = {a["ferramenta"] + str(i): a["ok"] for i, a in enumerate(d["acoes"])}
        assert list(ok.values()) == [True, True, True, True, False, False]
        tipos = [a["tipo"] for a in d["artefatos"]]
        assert tipos == ["grafico", "aprovacao", "aprovacao"] and all(a["turno"] == 1 for a in d["artefatos"])
        cid = d["id"]
        conv = c.get(f"/api/w/binary/ia-geral/{cid}").json()
        assert conv["mensagens"][0]["anexos"] == ["pacote.json"] and conv["anexos"][0]["pacote"] is True
        assert "pacote" not in str(conv["anexos"][0].get("verticais", ""))
        p_modelo, p_pacote = d["artefatos"][1]["id"], d["artefatos"][2]["id"]
        r = c.post(f"/api/w/binary/ia-geral/{cid}/aprovacoes/{p_modelo}", json={"decisao": "aprovar"}, headers=H)
        assert r.json()["artefato"]["status"] == "aprovada", r.text
        assert c.post(f"/api/w/binary/ia-geral/{cid}/aprovacoes/{p_modelo}", json={"decisao": "aprovar"}, headers=H).status_code == 409
        r = c.post(f"/api/w/binary/ia-geral/{cid}/aprovacoes/{p_pacote}", json={"decisao": "aprovar"}, headers=H)
        assert r.json()["artefato"]["status"] == "aprovada" and r.json()["artefato"]["resultado"]["aprendizados"] == 1
        from bx.db.session import factory
        from bx.db.models import Workspace
        from bx.executor import service as ex
        from sqlalchemy import select
        with factory()() as db:
            ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
            assert ex.config(db, ws)["modelos"][aid]["modelo"] == "bx-sdr-v2"
            assert ia_geral.modelo_do_executor(db, ws, aid) == "bx-sdr-v2"
        r = c.post("/api/w/binary/ia-geral", json={"mensagem": "e agora?", "conversa_id": cid}, headers=H)
        assert r.status_code == 200
        primeiro = vistos[-1]["messages"][-2]["content"]
        assert primeiro[0]["text"].startswith(ia_geral.NOTA) and "aprovou" in primeiro[0]["text"]
        conv = c.get(f"/api/w/binary/ia-geral/{cid}").json()
        assert [m["de"] for m in conv["mensagens"]] == ["user", "assistant", "user", "assistant"]
        assert not any(m["texto"].startswith(ia_geral.NOTA) for m in conv["mensagens"])
        login(c, "leitor@binaryxz.com")
        assert c.post(f"/api/w/binary/ia-geral/{cid}/aprovacoes/x", json={"decisao": "aprovar"}, headers=H).status_code == 403
    finally:
        ia_geral._client_factory = None


def test_ia_geral_streaming_sse(app_client):
    import json as _json
    from types import SimpleNamespace as NS
    from bx import ia_geral
    c = app_client

    class Bloco(NS):
        def model_dump(self, exclude_none=True):
            return {k: v for k, v in vars(self).items() if v is not None}

    respostas = [
        NS(stop_reason="tool_use", content=[
            Bloco(type="thinking", thinking="", signature="s0"),
            Bloco(type="tool_use", id="antes", name="pausar_tudo", input={"motivo": "não deve rodar"}),
            Bloco(type="fallback", model="claude-opus-4-8"),
            Bloco(type="text", text="Vou desenhar."),
            Bloco(type="tool_use", id="g", name="grafico", input={"titulo": "T", "tipo": "linha",
                  "series": [{"nome": "s", "pontos": [{"x": "a", "y": 1}, {"x": "b", "y": 2}]}]})]),
        NS(stop_reason="end_turn", content=[Bloco(type="text", text="Pronto, aqui está.")]),
    ]
    textos = [["Vou ", "desenhar."], ["Pronto, ", "aqui está."]]
    enviados = []

    class Stream:
        def __init__(self, i): self.i = i
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def __iter__(self):
            yield NS(type="text", text="replay", replayed=True)
            for t in textos[self.i]:
                yield NS(type="text", text=t, replayed=False)
        def get_final_message(self): return respostas[self.i]

    class Msgs:
        def stream(self, **kw):
            enviados.append(_json.loads(_json.dumps(kw["messages"], default=str)))
            return Stream(len(enviados) - 1)
    ia_geral._client_factory = lambda: NS(beta=NS(messages=Msgs()))
    try:
        login(c, "diretor@binaryxz.com")
        r = c.post("/api/w/binary/ia-geral/stream", data={"mensagem": "mostra"}, headers=H)
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        evs = [_json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
        tipos = [e["t"] for e in evs]
        assert "".join(e["d"] for e in evs if e["t"] == "texto") == "Vou desenhar.Pronto, aqui está."
        assert "replay" not in r.text
        assert tipos.index("artefato") < tipos.index("fim") and tipos[-1] == "fim"
        assert [e["ferramenta"] for e in evs if e["t"] == "ferramenta"] == ["grafico"]   # o pedido antes do fallback não roda
        fim = evs[-1]
        assert fim["resposta"] == "Pronto, aqui está." or "Pronto" in fim["resposta"]
        eco = enviados[1][-2]["content"]
        assert [b["type"] for b in eco] == ["fallback", "text", "tool_use"]
        from bx.db.session import factory
        from bx.db.models import KillSwitchRow
        from sqlalchemy import select
        with factory()() as db:
            assert not db.scalars(select(KillSwitchRow).where(KillSwitchRow.reason.like("%não deve rodar%"))).first()
        conv = c.get(f"/api/w/binary/ia-geral/{fim['id']}").json()
        assert conv["artefatos"][0]["tipo"] == "grafico" and [m["de"] for m in conv["mensagens"]] == ["user", "assistant"]
        r = c.post("/api/w/binary/ia-geral/stream", data={"mensagem": "x", "conversa_id": "00000000-0000-0000-0000-000000000000"}, headers=H)
        assert r.status_code == 404
        login(c, "leitor@binaryxz.com")
        assert c.post("/api/w/binary/ia-geral/stream", data={"mensagem": "x"}, headers=H).status_code == 403
    finally:
        ia_geral._client_factory = None


def test_token_api_sessao_claude_escopo_fechado(app_client):
    from bx.executor.atuacoes import do_workspace
    c = app_client
    login(c, "diretor@binaryxz.com")
    r = c.post("/api/w/binary/ia-geral/acesso", json={"nome": "Claude Code", "escopo": "operar", "dias": 30}, headers=H)
    assert r.status_code == 200, r.text
    tok, tid = r.json()["token"], r.json()["id"]
    assert tok.startswith("bxk_")
    assert "token" not in c.get("/api/w/binary/ia-geral/acesso").json()["tokens"][0]
    leit = c.post("/api/w/binary/ia-geral/acesso", json={"nome": "leitura", "escopo": "leitura"}, headers=H).json()["token"]
    c.cookies.clear()
    B = {"Authorization": f"Bearer {tok}"}
    assert c.get("/api/me", headers=B).status_code == 200
    assert c.get("/api/w/binary/verticais", headers=B).status_code == 200
    assert c.get("/api/w/binary/ia-geral/ferramentas", headers=B).json()["ferramentas"]
    for url in ("/api/w/binary/verticais/fintech/conversas", "/api/w/binary/accounts", "/api/w/binary/prospect/leads",
                "/api/w/binary/ia-geral/acesso", "/api/cofre", "/api/w/core/verticais"):
        assert c.get(url, headers=B).status_code == 403, url
    assert c.post("/api/w/binary/kill-switches/x/release", headers=B).status_code == 403
    assert c.post("/api/w/binary/ia-geral/acesso", json={"nome": "x", "escopo": "operar"}, headers=B).status_code == 403
    r = c.post("/api/w/binary/ia-geral/ferramenta/definir_modo", json={"argumentos": {"integracao": "chatwoot", "modo": "on", "motivo": "x"}}, headers=B)
    assert r.status_code == 200 and r.json()["ok"] is False and "off, dry_run ou shadow" in r.json()["erro"]
    aid = do_workspace("binary")[0]["id"]
    r = c.post("/api/w/binary/ia-geral/ferramenta/propor", json={"argumentos": {"acao": "trocar_modelo_executor",
               "argumentos": {"atuacao": aid, "modelo": "bx-v3"}, "resumo": "teste"}}, headers=B).json()
    assert r["ok"] and r["artefatos"][0]["status"] == "pendente"
    cid, aprov = r["conversa"], r["artefatos"][0]["id"]
    assert c.post(f"/api/w/binary/ia-geral/{cid}/aprovacoes/{aprov}", json={"decisao": "aprovar"}, headers=B).status_code == 403
    assert c.post("/api/w/binary/ia-geral/ferramenta/panorama", json={}, headers={"Authorization": f"Bearer {leit}"}).status_code == 403
    assert c.get("/api/w/binary/verticais", headers={"Authorization": f"Bearer {leit}"}).status_code == 200
    login(c, "diretor@binaryxz.com")
    conv = c.get(f"/api/w/binary/ia-geral/{cid}").json()
    assert conv["titulo"] == "Sessão Claude · Claude Code" and conv["artefatos"][0]["status"] == "pendente"
    assert c.post(f"/api/w/binary/ia-geral/{cid}/aprovacoes/{aprov}", json={"decisao": "aprovar"}, headers=H).json()["artefato"]["status"] == "aprovada"
    assert c.delete(f"/api/w/binary/ia-geral/acesso/{tid}", headers=H).json()["revogado"] is True
    c.cookies.clear()
    assert c.get("/api/w/binary/verticais", headers=B).status_code == 401


def test_ia_geral_motor_binary_ferramentas_por_texto(app_client, monkeypatch):
    from bx import ia_geral as ia
    from bx.db.models import Workspace
    from bx.db.session import factory
    pedidos = []

    class Plat:
        def _req(self, metodo, caminho, json=None):
            pedidos.append(json)
            if len(pedidos) == 1:
                txt = '<think>vou ver</think><ferramenta>{"nome": "panorama", "argumentos": {}}</ferramenta>'
            elif len(pedidos) == 2:
                txt = '<ferramenta>{"nome": "definir_modo", "argumentos": {"integracao": "chatwoot", "modo": "on", "motivo": "x"}}</ferramenta>'
            else:
                txt = "Tudo certo: o Chatwoot segue fora do envio real."
            return {"choices": [{"message": {"content": txt}}]}

    monkeypatch.setattr(ia, "_client_factory", lambda: ia.BinaryMotor(Plat(), "qwen3.6-binary-35b-a3b"))
    eventos = []
    with factory()() as db:
        ws = db.query(Workspace).filter_by(slug="binary").one()
        assert ia.motor(ws) == "binary" and ia.nome_modelo(ws) == "qwen3.6-binary-35b-a3b"
        assert ia.motor(db.query(Workspace).filter_by(slug="core").one()) == "anthropic"
        _, texto, feitas = ia.conversar(db, ws, "diretor@binaryxz.com", [], "Como estamos? Meu tel 11 99999-8888",
                                        role="director")
    assert texto == "Tudo certo: o Chatwoot segue fora do envio real."
    assert [f["ferramenta"] for f in feitas] == ["panorama", "definir_modo"]
    assert feitas[0]["ok"] and not feitas[1]["ok"]                      # travas valem para o modelo da Binary também
    sis = pedidos[0]["messages"][0]["content"]
    assert "<ferramenta>" in sis and "- propor {" in sis
    assert "99999-8888" not in pedidos[0]["messages"][-1]["content"]   # contato mascarado
    ultimo = pedidos[2]["messages"]
    assert "Resultado de panorama" in ultimo[-3]["content"] and "Resultado de definir_modo (ERRO)" in ultimo[-1]["content"]


def test_plat_roteiro_opus_e_screening(app_client, monkeypatch, tmp_path):
    import json as _j
    from types import SimpleNamespace as NS
    from bx import ia_geral as ia, ia_plat, ia_video, screening as scr
    from bx.api import screening as api_scr
    from bx.db.models import ScreeningCanal, Workspace
    from bx.db.session import factory
    from bx.executor import binaryplat
    monkeypatch.setenv("BX_COFRE", str(tmp_path / "cofre.json"))
    chamadas = []

    class Plat:
        def _req(self, m, path, **kw):
            chamadas.append((m, path, kw.get("json")))
            if path == "/rag/collections" and m == "GET":
                return {"collections": [{"id": "c1", "name": "objecoes"}]}
            if path == "/rag/search":
                return {"results": [{"text": "preço: mostrar ROI em 30 dias", "score": 0.9}]}
            if path == "/balance":
                return {"balance": 12.5}
            if path.startswith("/rag/collections/c1/files"):
                return {"id": "f1"}
            return {"data": []}
    monkeypatch.setattr(binaryplat.BinaryPlat, "do_ambiente", classmethod(lambda cls, http=None: Plat()))
    with factory()() as db:
        b = db.query(Workspace).filter_by(slug="binary").one()
        core = db.query(Workspace).filter_by(slug="core").one()
        r = ia.executar(db, b, "dir@x", "binary_plat", {"acao": "rag_buscar", "argumentos": {"consulta": "preço", "colecoes": ["inventada"]}})
        assert r["resultados"][0]["texto"].startswith("preço") and chamadas[-1][2]["collection_ids"] == ["c1"]
        t = ia.Turno(anexos=[{"id": "a1", "nome": "notas.md", "texto": "Objeção comum: preço alto. Resposta: ROI."}])
        assert ia.executar(db, b, "dir@x", "binary_plat", {"acao": "arquivo_adicionar", "argumentos": {"colecao": "objecoes", "anexo_id": "a1"}}, turno=t)["arquivo"] == "notas.md"
        try:
            ia.executar(db, core, "dir@x", "binary_plat", {"acao": "saldo"})
            raise AssertionError("Core não pode mandar dados à plat")
        except PermissionError:
            pass
        try:
            ia_plat.validar_proposta(b, "agente_plat", {"objetivo": "pesquisar concorrentes na Irlanda", "usar_carteira": True})
            raise AssertionError("carteira nunca")
        except PermissionError:
            pass
        assert ia_plat.resumo(b)["saldo"] == {"balance": 12.5}

        pedido = {}

        def criar(**kw):
            pedido.update(kw)
            return NS(stop_reason="end_turn", content=[NS(type="text", text=_j.dumps({
                "titulo": "Pix sem fricção", "gancho": "Seu cliente desiste no checkout?", "cenas": [
                    {"segundos": 3, "narracao": "Gancho", "visual": "tela", "texto_tela": "3s"}] * 3,
                "cta": "Fale com a gente", "legenda": "...", "hashtags": ["fintech"], "afirmacoes_a_checar": ["taxa de 20%"]}))])
        monkeypatch.setattr(ia_video, "_client_factory", lambda: NS(beta=NS(messages=NS(create=criar))))
        t = ia.Turno()
        r = ia.executar(db, b, "dir@x", "roteiro_video", {"tema": "checkout pix", "formato": "reels", "duracao_s": 30}, turno=t)
        assert pedido["model"] == "claude-opus-5-5" and t.artefatos[0]["tipo"] == "roteiro" and r["checar"] == ["taxa de 20%"]

    # screening: WhatsApp Cloud + Brevo com respostas falsas; o resto sem chave
    monkeypatch.setenv("BX_META_TOKEN", "tok-meta-teste-123456")
    monkeypatch.setenv("BX_META_WABA_ID", "999")
    monkeypatch.setenv("BX_META_ADS_TOKEN", "tok-meta-normal-987654")
    monkeypatch.delenv("BX_CHATWOOT_TOKEN", raising=False)

    def get(url, params=None, headers=None):
        f = (params or {}).get("fields", "")
        if url.endswith("/999") and f.startswith("analytics"):
            d = {"analytics": {"data_points": [{"start": 1790823600, "end": 1793502000, "sent": 400, "delivered": 380}]}}
        elif url.endswith("/999"):
            d = {"id": "999", "name": "Binary XZ Europe"}
        elif url.endswith("/message_templates"):
            d = {"data": [{"name": "fintech_abertura_v3", "status": "APPROVED", "category": "MARKETING", "language": "pt_BR"}]}
        elif url.endswith("/phone_numbers"):
            d = {"data": [{"verified_name": "Binary XZ Europe", "quality_rating": "GREEN"}]}
        elif "adaccounts" in url:
            d = {"error": {"message": "Unsupported get request"}}
        elif url.endswith("/me/accounts"):
            d = {"data": [{"name": "Binary XZ", "instagram_business_account": {"id": "77", "username": "binaryxz", "followers_count": 900, "media_count": 40}}]}
        elif url.endswith("/77/media"):
            d = {"data": [{"caption": "Agro OS: colheita sem planilha\n#agro", "media_type": "VIDEO", "timestamp": "2026-11-02T10:00:00+0000",
                           "like_count": 120, "comments_count": 8}]}
        else:
            d = {}
        return NS(status_code=200, json=lambda: d)
    monkeypatch.setattr(scr, "_http_factory", lambda: NS(get=get))
    monkeypatch.setattr(scr, "_chatwoot", lambda db, actor, dias: {})
    monkeypatch.setattr(api_scr, "_sincrono", True)
    c = app_client
    login(c, "diretor@binaryxz.com")
    assert c.post("/api/w/binary/screening/rodar", headers=H).status_code == 200
    canais = {x["canal"]: x for x in c.get("/api/w/binary/screening").json()["canais"]}
    assert canais["whatsapp_cloud"]["status"] == "ok" and canais["whatsapp_cloud"]["dados"]["contas"][0]["enviadas_12m"] == 400
    assert canais["meta_ads"]["status"] == "sem_permissao" and canais["instagram"]["status"] == "ok"
    assert canais["agenda_calendly"]["status"] == "sem_chave" and "wati" not in canais
    fin = c.get("/api/w/binary/screening/vertical/fintech").json()["campanhas"]
    agro = c.get("/api/w/binary/screening/vertical/agro").json()["campanhas"]
    assert fin[0]["nome"] == "fintech_abertura_v3" and agro[0]["curtidas"] == 120
    assert "tok-meta" not in _j.dumps(canais)
    with factory()() as db:
        core = db.query(Workspace).filter_by(slug="core").one()
        assert not db.query(ScreeningCanal).filter_by(workspace_id=core.id, canal="instagram").count()


def test_motor_binary_streaming_esconde_blocos():
    import json as _j
    from contextlib import contextmanager
    from types import SimpleNamespace as NS
    from bx import ia_geral as ia
    partes = ["<think>vou ", "pensar</think>Olá, ", "vou ler o ", "panorama.\n<ferr", 'amenta>{"nome": "panorama", ', '"argumentos": {}}</ferramenta>']
    linhas = [f"data: {_j.dumps({'choices': [{'delta': {'content': p}}]})}" for p in partes] + ["data: [DONE]"]

    @contextmanager
    def stream(method, url, headers, json):
        assert json["stream"] is True and "Ferramentas" in json["messages"][0]["content"]
        yield NS(status_code=200, iter_lines=lambda: iter(linhas))
    m = ia.BinaryMotor(NS(base_url="https://plat/v1", key="k", http=NS(stream=stream)), "qwen3.6-binary-35b-a3b")
    eventos = []
    r = ia._chamar(m, dict(system="s", messages=[{"role": "user", "content": "oi"}], max_tokens=100), eventos.append)
    texto = "".join(e["d"] for e in eventos if e["t"] == "texto")
    assert texto.strip() == "Olá, vou ler o panorama.", texto
    assert r.stop_reason == "tool_use" and r.content[-1].name == "panorama"


def test_motor_binary_stream_caido_refaz_sem_stream():
    import httpx
    import json as _j
    from contextlib import contextmanager
    from types import SimpleNamespace as NS
    from bx import ia_geral as ia
    def linhas():
        yield f"data: {_j.dumps({'choices': [{'delta': {'content': 'Olá, o sal'}}]})}"
        raise httpx.RemoteProtocolError("peer closed connection without sending complete message body")

    @contextmanager
    def stream(method, url, headers, json):
        yield NS(status_code=200, iter_lines=linhas)
    chamadas = []
    def _req(metodo, caminho, json):
        chamadas.append(caminho)
        if len(chamadas) == 1:
            raise httpx.RemoteProtocolError("caiu de novo")
        return {"choices": [{"message": {"content": "Olá, o saldo é US$ 99."}}]}
    m = ia.BinaryMotor(NS(base_url="https://plat/v1", key="k", http=NS(stream=stream), _req=_req), "qwen3.6-binary-35b-a3b")
    r = ia._chamar(m, dict(system="s", messages=[{"role": "user", "content": "saldo?"}], max_tokens=100), lambda e: None)
    assert r.stop_reason == "end_turn" and "US$ 99" in r.content[0].text and len(chamadas) == 2


def test_reunioes_padrao_no_boot_nao_sobrescreve(db_factory=None):
    from bx.atendimento import aplicar_padrao, a_partir
    from bx.db.session import factory
    from bx.db.models import Workspace
    from bx.executor import service as ex
    from sqlalchemy import select
    with factory()() as db:
        wss = list(db.scalars(select(Workspace)))
        if len(wss) < 2:
            return
        ex.salvar_config(db, wss[0], reunioes_a_partir="2027-02-01")
        for w in wss[1:]:
            c = ex.setting(db, w); c.config = {k: v for k, v in (c.config or {}).items() if k != "reunioes_a_partir"}
        db.commit()
    feitos = aplicar_padrao(factory)
    with factory()() as db:
        wss = list(db.scalars(select(Workspace)))
        assert str(a_partir(db, wss[0])) == "2027-02-01"
        assert all(str(a_partir(db, w)) == "2027-01-04" for w in wss[1:]) and wss[0].slug not in feitos


def test_motor_binary_sem_stream_como_conector():
    from types import SimpleNamespace as NS
    from bx import ia_geral as ia
    def _req(metodo, caminho, json):
        assert json["stream"] is False
        return {"choices": [{"message": {"content": "<think>x</think>Saldo: US$ 99,85."}}]}
    m = ia.BinaryMotor(NS(base_url="https://plat/v1", key="k", _req=_req, http=None), "qwen3.6-binary-35b-a3b")
    m.usar_stream = False
    ev = []
    r = ia._chamar(m, dict(system="s", messages=[{"role": "user", "content": "saldo?"}], max_tokens=100), ev.append)
    assert "".join(e["d"] for e in ev if e["t"] == "texto").strip() == "Saldo: US$ 99,85." and r.stop_reason == "end_turn"


def test_motor_binary_504_vira_aviso_claro_e_nao_mascara_resultado():
    import pytest
    from types import SimpleNamespace as NS
    from bx import ia_geral as ia
    from bx.executor.binaryplat import BinaryPlatErro
    def fora(metodo, caminho, json):
        raise BinaryPlatErro("POST /chat/completions: HTTP 504 <html>")
    m = ia.BinaryMotor(NS(base_url="x", key="k", _req=fora, http=None), "m"); m.usar_stream = False
    with pytest.raises(ia.IAIndisponivel, match="fora do ar"):
        m.create(system="s", messages=[{"role": "user", "content": "oi"}])
    corpo = m._corpo("s", [{"role": "user", "content": "meu fone 11 98765-4321"},
                           {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "binary_plat", "input": {}}]},
                           {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "saldo 99.85"}]}], 100)
    assert "98765" not in corpo["messages"][1]["content"] and "99.85" in corpo["messages"][-1]["content"]


def test_aviso_whatsapp_de_aprovacao(monkeypatch):
    from types import SimpleNamespace as NS
    from bx import aprovacao_whatsapp as aw
    aw._ultimo.clear(); aw.enviados.clear()
    chamadas = []

    class C:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def post(self, url, headers, json):
            chamadas.append(json)
            if json["type"] == "text":   # fora da janela de 24h
                return NS(status_code=400, content=b"x", json=lambda: {"error": {"code": 131047, "message": "Re-engagement message"}})
            return NS(status_code=200, content=b"x", json=lambda: {"messages": [{"id": "wamid.1"}]})
    monkeypatch.setattr(aw, "_http_factory", lambda: C())
    assert aw._numero() == "5511970642908"                           # número padrão do dono
    monkeypatch.setenv("BX_APROVACAO_WHATSAPP", "-")                  # "-" desliga
    aw.avisar("t1", "teste", "resumo", "/w/binary/ia-geral")
    assert not chamadas
    monkeypatch.setenv("BX_APROVACAO_WHATSAPP", "+55 11 90000-0000")
    monkeypatch.setenv("BX_META_TOKEN", "tok-teste-123456789")
    monkeypatch.setenv("BX_META_PHONE_ID", "123")
    monkeypatch.setenv("BX_APROVACAO_TEMPLATE", "-")                 # modelo desligado: só tenta texto
    aw.avisar("t1", "teste", "resumo", "/w/binary/ia-geral")
    assert chamadas[0]["to"] == "5511900000000" and len(chamadas) == 1 and aw.enviados[-1]["ok"] is False
    monkeypatch.delenv("BX_APROVACAO_TEMPLATE")                      # padrão: bx_aprovacao_dono
    aw._ultimo.clear()
    aw.avisar("t2", "IA propôs: definir_modo", "ligar dry-run", "/w/binary/ia-geral")
    assert chamadas[-1]["template"]["name"] == "bx_aprovacao_dono" and aw.enviados[-1] == {**aw.enviados[-1], "ok": True, "via": "modelo"}
    aw.avisar("t2", "de novo", "x", "/")    # mesma chave em menos de 10 min: não repete
    assert len(chamadas) == 3


def test_ia_geral_sistema_concorrente_proposta_e_codigo(app_client, monkeypatch):
    from types import SimpleNamespace as NS
    from bx import ia_geral, ia_github, ia_sistema
    c = app_client
    ia_sistema._app = c.app

    class Bloco(NS):
        def model_dump(self, exclude_none=True):
            return {k: v for k, v in vars(self).items() if v is not None}

    vistos = []

    class Msgs:
        def create(self, **kw):
            vistos.append(kw)
            if len(vistos) == 1:
                return NS(stop_reason="tool_use", content=[
                    Bloco(type="tool_use", id="s1", name="sistema", input={"metodo": "POST", "caminho": "radar/competitors",
                          "corpo": {"name": "Numes AI", "website": "https://numes.ai/", "products": ["ai"], "category": "ai_platform"}}),
                    Bloco(type="tool_use", id="s2", name="sistema", input={"metodo": "GET", "caminho": "/api/w/binary/radar"}),
                    Bloco(type="tool_use", id="s3", name="sistema", input={"metodo": "PUT", "caminho": "executor/config", "corpo": {}}),
                    Bloco(type="tool_use", id="s4", name="sistema", input={"metodo": "POST", "caminho": "kill-switches/x/release"}),
                    Bloco(type="tool_use", id="s5", name="sistema", input={"metodo": "GET", "caminho": "scanner/conversas"}),
                    Bloco(type="tool_use", id="s6", name="sistema", input={"metodo": "PATCH", "caminho": "integrations/chatwoot",
                          "corpo": {"mode": "on"}}),
                    Bloco(type="tool_use", id="p1", name="propor", input={"acao": "chamar_sistema", "resumo": "pausa geral",
                          "argumentos": {"metodo": "POST", "caminho": "kill-switches", "corpo": {"scope": "workspace", "value": "binary", "reason": "teste IA"}}}),
                    Bloco(type="tool_use", id="p2", name="propor", input={"acao": "mudar_codigo", "resumo": "nova função",
                          "argumentos": {"titulo": "Exportar concorrentes", "pedido": "Criar botão na tela Radar que exporta os concorrentes em CSV com nome, site e produtos."}}),
                    Bloco(type="tool_use", id="p3", name="propor", input={"acao": "chamar_sistema", "resumo": "x",
                          "argumentos": {"metodo": "POST", "caminho": "executor/outbox/1/decisao", "corpo": {}}})])
            return NS(stop_reason="end_turn", content=[Bloco(type="text", text="Cadastrei a Numes AI.")])
    ia_geral._client_factory = lambda: NS(beta=NS(messages=Msgs()))
    issues = []

    class G:
        def __init__(self, h): self.h = h
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def post(self, url, json):
            issues.append((url, json))
            return NS(status_code=201, text="", json=lambda: {"number": 7, "html_url": "https://github.com/x/y/issues/7"})
    monkeypatch.setattr(ia_github, "_http_factory", G)
    monkeypatch.setenv("BX_GITHUB_TOKEN", "ghp_teste_123456789")
    try:
        login(c, "diretor@binaryxz.com")
        r = c.post("/api/w/binary/ia-geral", json={"mensagem": "cadastre numes.ai como concorrente do AI OS"}, headers=H)
        assert r.status_code == 200, r.text
        d = r.json()
        ok = [(a["ferramenta"], a["ok"]) for a in d["acoes"]]
        assert ok == [("sistema", True), ("sistema", True), ("sistema", True), ("sistema", False), ("sistema", False),
                      ("sistema", False), ("propor", True), ("propor", True), ("propor", False)], ok
        res = next(m["content"] for m in vistos[1]["messages"] if isinstance(m["content"], list)
                   and m["content"] and m["content"][0].get("type") == "tool_result")
        assert '"precisa_aprovacao": true' in res[2]["content"]
        radar = c.get("/api/w/binary/radar").json()
        numes = [x for x in radar["competitors"] if x["name"] == "Numes AI"]
        assert numes and numes[0]["products"] == ["ai"]
        cid = d["id"]
        kill, cod = d["artefatos"][0]["id"], d["artefatos"][1]["id"]
        r = c.post(f"/api/w/binary/ia-geral/{cid}/aprovacoes/{cod}", json={"decisao": "aprovar"}, headers=H)
        assert r.json()["artefato"]["resultado"]["tarefa"] == 7, r.text
        assert issues[0][1]["labels"] == ["claude"] and "@claude" in issues[0][1]["body"] and "binaryxz/" in issues[0][0]
        r = c.post(f"/api/w/binary/ia-geral/{cid}/aprovacoes/{kill}", json={"decisao": "aprovar"}, headers=H)
        assert r.json()["artefato"]["status"] == "aprovada", r.text
        assert "teste IA" in c.get("/api/w/binary/kill-switches").text
    finally:
        ia_geral._client_factory = None
        ia_sistema._app = None


def test_motor_binary_tolera_json_e_tag_errados():
    from bx.ia_geral import BinaryMotor as B
    r = B._resposta('<ferramenta>{"nome": "sistema", "argumentos": {"metodo": "POST", "corpo": {"name": "N"}}</ferramenta>')
    assert r.stop_reason == "tool_use" and r.content[-1].input["corpo"] == {"name": "N"}       # faltou uma chave
    r = B._resposta('<ferramenta>{"nome": "a", "argumentos": {}}<ferramenta> <ferramenta>{"nome": "b", "argumentos": {}}<ferramenta>')
    assert [b.name for b in r.content] == ["a", "b"]                                              # fechamento sem barra


AGRO_RETAIL_CSV = """cnpj,razao_social,nome_fantasia,cnae_fiscal_principal,cnae_fiscal_secundaria,data_inicio_atividade,capital_social,uf,municipio,ddd_1,telefone_1,ddd_2,telefone_2,correio_eletronico,nome_decisor,documento_decisor,qualificacao_socio,data_entrada_sociedade
44444444000144,COOPERATIVA AGROPECUARIA VALE VERDE,COOPVALE,4623199,"4683400,5211701",20050101,3000000,MT,9067,65,999887766,,,credito@coopvale.com.br,JOAO PRESIDENTE,***1**,16,20100101
55555555000155,LOJA DA MARIA MODA LTDA,MARIA MODA E-COMMERCE,4781400,"4782201",20150101,400000,SP,7107,11,987650000,,,contato@mariamoda.com.br,MARIA,***2**,49,20150101
66666666000166,PADARIA DO ZE LTDA,PADARIA,1091101,,20200101,50000,MG,4123,31,33334444,,,,,,,
77777777000177,AGRO PEQUENO LTDA,,0161099,,20240101,20000,GO,1,62,999990000,,,,,,,
"""


def test_prospeccao_agro_e_retail_com_regras_do_setor(app_client):
    d = login(app_client, "diretor@binaryxz.com")
    ov = d.get("/api/w/binary/prospect").json()
    assert set(ov["verticais"]) >= {"fintech", "agro", "retail"} and ov["verticais"]["agro"]["icp"]["capital_minimo"] == 500000
    assert "cooperativa" in ov["verticais"]["agro"]["abordagem"].lower()
    r = d.post("/api/w/binary/prospect/importar", data={"vertical": "agro"},
               files={"arquivo": ("agro.csv", AGRO_RETAIL_CSV, "text/csv")}, headers=H)
    assert r.status_code == 200, r.text
    st = r.json()["stats"]
    assert st["novos"] == 1 and st["fora_do_icp"] == 3, st          # só a cooperativa: varejo, padaria e o agro pequeno ficam fora
    itens = d.get("/api/w/binary/prospect/leads", params={"vertical": "agro"}).json()["itens"]
    coop = next(i for i in itens if i["cnpj"].startswith("4444"))
    assert coop["vertical"] == "agro"
    full = d.get(f"/api/w/binary/prospect/leads/{coop['id']}").json()
    assert any("cooperativa" in x for x in full["score_reasons"]) and any("porte do Agro OS" in x for x in full["score_reasons"])
    assert {c["codigo"] for c in full["cnaes_alvo"]} == {"4623199", "4683400", "5211701"}
    r = d.post("/api/w/binary/prospect/importar", data={"vertical": "retail"},
               files={"arquivo": ("retail.csv", AGRO_RETAIL_CSV, "text/csv")}, headers=H)
    st = r.json()["stats"]
    assert st["novos"] == 1, st
    loja = next(i for i in d.get("/api/w/binary/prospect/leads", params={"vertical": "retail"}).json()["itens"])
    full = d.get(f"/api/w/binary/prospect/leads/{loja['id']}").json()
    assert loja["cnpj"].startswith("5555") and any("e-commerce" in x for x in full["score_reasons"])
    assert d.get("/api/w/binary/prospect").json()["por_vertical"]["agro"]["total"] == 1
    r = d.put("/api/w/binary/prospect/icp", json={"vertical": "agro", "limiar": 0.2, "capital_maximo": None,
                                                   "capital_minimo": 800000, "ufs": ["mt", "go"]}, headers=H)
    assert r.status_code == 200 and r.json()["capital_minimo"] == 800000 and r.json()["ufs"] == ["MT", "GO"]
    assert d.get("/api/w/binary/prospect").json()["icp"]["limiar"] == 0.35        # o ICP do Fintech não mudou


def test_frentes_novas_entram_uma_vez_nas_verticais_existentes(app_client):
    from sqlalchemy import select
    from bx.db.models import Vertical, Workspace
    from bx.db.session import factory
    from bx.verticais import service as vs
    with factory()() as db:
        ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
        v = db.scalar(select(Vertical).where(Vertical.workspace_id == ws.id, Vertical.code == "agro"))
        if v is None:
            vs.semear(db, ws)
            db.commit()
            v = db.scalar(select(Vertical).where(Vertical.workspace_id == ws.id, Vertical.code == "agro"))
        v.atuacoes = ["social_conteudo"]                      # como estava em produção antes desta versão
        db.commit()
    vs.sincronizar(factory)
    with factory()() as db:
        v = db.scalar(select(Vertical).where(Vertical.workspace_id == ws.id, Vertical.code == "agro"))
        assert v.atuacoes[0] == "prospeccao_agro"
        assert "Prospecção Agro OS" in vs.rotina_atual(db, ws, "agro").texto
        v.atuacoes = ["social_conteudo"]                      # o dono tirou: não volta
        db.commit()
    vs.sincronizar(factory)
    with factory()() as db:
        v = db.scalar(select(Vertical).where(Vertical.workspace_id == ws.id, Vertical.code == "agro"))
        assert v.atuacoes == ["social_conteudo"]


def test_comecar_o_dia_lista_o_que_falta(app_client, tmp_path, monkeypatch):
    monkeypatch.setenv("BX_COFRE", str(tmp_path / "c.json"))
    d = login(app_client, "diretor@binaryxz.com")
    r = d.get("/api/w/binary/inicio")
    assert r.status_code == 200, r.text
    j = r.json()
    ids = {i["id"]: i for i in j["itens"]}
    assert {"ia", "chatwoot", "whatsapp", "email", "busca", "executor", "aprovacoes", "prospeccao"} <= set(ids)
    assert ids["email"]["estado"] == "falta" and ids["chatwoot"]["estado"] == "falta"
    assert [i["estado"] for i in j["itens"]] == sorted((i["estado"] for i in j["itens"]), key={"falta": 0, "atencao": 1, "ok": 2}.get)
    assert "smtp" not in r.text.lower() or "senha" in ids["email"]["detalhe"]   # só estado, nunca valor


def test_cofre_le_smtp_do_zoho_e_ignora_linhas_vazias():
    from bx import cofre
    env = b"SMTP_HOST=SMTP_PORT=587\nSMTP_USER=SMTP_PASSWORD=\nSMTP_HOST=smtp.zoho.com\nSMTP_PORT=465\n" \
          b"SMTP_USER=vendas@exemplo-bx.com\nSMTP_PASSWORD=Ab3dEf6hIj9k\nEVO_URL=COLE_AQUI\nCHATWOOT_ACCOUNT_ID=123\nCHATWOOT_ACCOUNT_ID=8\n"
    c = cofre.candidatos("x.env", env)
    assert c["smtp_host"] == ["smtp.zoho.com"] and c["smtp_port"][0] == "465" and c["smtp_password"] == ["Ab3dEf6hIj9k"]
    assert "evolution_url" not in c and c["chatwoot_conta"][0] == "8"


def _cofre_zoho(tmp_path, monkeypatch):
    monkeypatch.setenv("BX_COFRE", str(tmp_path / "c.json"))
    from bx import cofre
    for k, v in (("zoho_client_id", "1000.CLIENTEIDFALSO"), ("zoho_client_secret", "segredo-falso-123456"),
                 ("zoho_refresh_token", "1000.refresh.falso.123456789")):
        cofre.definir(k, v)


def test_email_zoho_fila_dry_run_on_e_supressao(app_client, tmp_path, monkeypatch):
    import httpx
    from sqlalchemy import select
    from bx import email_zoho
    from bx.db.models import ExecAction, Suppression, Workspace
    from bx.db.session import factory
    from bx.policy.suppression import key_hash
    _cofre_zoho(tmp_path, monkeypatch)
    email_zoho._cache.clear()
    enviados = []

    def zoho(req: httpx.Request):
        assert "refresh" not in str(req.url) and "segredo" not in str(req.url)        # segredo nunca na URL
        if req.url.path.endswith("/oauth/v2/token"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if req.url.path == "/api/accounts":
            return httpx.Response(200, json={"data": [{"accountId": "77", "primaryEmailAddress": "vendas@bx.test"}]})
        enviados.append(__import__("json").loads(req.content))
        return httpx.Response(200, json={"status": {"code": 200}})
    monkeypatch.setattr(email_zoho, "_http_factory", lambda: httpx.Client(transport=httpx.MockTransport(zoho)))
    from datetime import datetime, timezone
    from bx.db.models import KillSwitchRow
    with factory()() as db:   # outro teste pode ter deixado um kill switch ativo: aqui começamos sem
        for k in db.scalars(select(KillSwitchRow).where(KillSwitchRow.released_at.is_(None))):
            k.released_at, k.released_by = datetime.now(timezone.utc), "teste"
        db.commit()
    d = login(app_client, "diretor@binaryxz.com")
    assert d.post("/api/w/binary/email/verificar", headers=H).json() == {"ok": True, "remetente": "ve•••@bx.test"}
    d.post("/api/w/binary/prospect/importar", files={"arquivo": ("leads.csv", LEADS_CSV, "text/csv")}, headers=H)
    pag = next(i for i in d.get("/api/w/binary/prospect/leads").json()["itens"] if i["cnpj"].startswith("1111"))
    r = d.post(f"/api/w/binary/prospect/leads/{pag['id']}/email", json={"assunto": "Olá", "texto": "vimos seu interesse em nós"}, headers=H)
    assert r.status_code == 422                                                       # promessa falsa barrada
    r = d.post(f"/api/w/binary/prospect/leads/{pag['id']}/email", json={"assunto": "Pagamentos", "texto": "Oi, sou da Binary XZ, posso mostrar?"}, headers=H)
    aid = r.json()["id"]
    assert d.post(f"/api/w/binary/executor/outbox/{aid}/decisao", json={"aprovar": True}, headers=H).status_code == 200
    with factory()() as db:
        ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
        assert email_zoho.despachar(db, ws)["trava"] == "integração email desligada" and not enviados
        db.commit()
    d.patch("/api/w/binary/integrations/email", json={"mode": "dry_run", "reason": "teste"}, headers=H)
    with factory()() as db:
        ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
        assert "dry_run" in email_zoho.despachar(db, ws)["trava"] and not enviados
        db.commit()
    d.patch("/api/w/binary/integrations/email", json={"mode": "on", "reason": "teste"}, headers=H)
    with factory()() as db:
        ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
        assert email_zoho.despachar(db, ws) == {"enviados": 1, "falhas": 0}
        db.commit()
        x = db.get(ExecAction, __import__("uuid").UUID(aid))
        assert x.status == "enviado"
    assert enviados[0]["toAddress"] == "contato@pagfacil.com.br" and enviados[0]["subject"] == "Pagamentos"
    # supressão depois da aprovação: não sai
    r = d.post(f"/api/w/binary/prospect/leads/{pag['id']}/email", json={"assunto": "De novo", "texto": "Oi, segue o material combinado."}, headers=H)
    aid2 = r.json()["id"]
    d.post(f"/api/w/binary/executor/outbox/{aid2}/decisao", json={"aprovar": True}, headers=H)
    with factory()() as db:
        ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
        db.add(Suppression(workspace_id=ws.id, channel="*", key_hash=key_hash("contato@pagfacil.com.br"), key_hint="•", reason="opt-out", source="t"))
        db.commit()
        assert email_zoho.despachar(db, ws) == {"enviados": 0, "falhas": 1}
        db.commit()
    assert len(enviados) == 1
    d.patch("/api/w/binary/integrations/email", json={"mode": "off", "reason": "fim do teste"}, headers=H)


def test_enriquecimento_pelo_navegador_da_plat_so_aceita_o_que_foi_aberto(monkeypatch, tmp_path):
    import httpx, json as J
    from bx.prospect import agente_plat
    from bx.prospect.enrich import Lead
    monkeypatch.setenv("BX_COFRE", str(tmp_path / "c.json"))
    from bx import cofre
    cofre.definir("binary_plat_key", "bx_chave_falsa_1234567890")
    pedidos = []

    def plat(req: httpx.Request):
        corpo = J.loads(req.content)
        pedidos.append(corpo)
        evs = [{"passo": 1, "ferramenta": "navegador", "args": {"url": "https://coopvale.com.br/contato"},
                "resultado": "Cooperativa Vale Verde · Fale conosco (65) 3549-1234 · linkedin.com/company/coopvale"},
               {"passo": 2, "texto": json_final, "concluido": True}]
        txt = "".join(f"data: {J.dumps(e)}\n\n" for e in evs) + "data: [DONE]\n\n"
        return httpx.Response(200, text=txt, headers={"content-type": "text/event-stream"})
    json_final = J.dumps({"site_oficial": "https://coopvale.com.br", "fonte_site": "https://coopvale.com.br/contato",
                          "telefone_comercial": "(65) 3549-1234", "fonte_telefone": "https://coopvale.com.br/contato",
                          "whatsapp_publico": "(65) 99999-0000", "fonte_whatsapp": "https://inventado.com.br",
                          "linkedin_empresa": "https://www.linkedin.com/company/coopvale", "funcionarios": "201-500",
                          "linkedin_decisor": "https://www.linkedin.com/in/inventado"})
    monkeypatch.setattr(agente_plat, "_http_factory", lambda: httpx.Client(transport=httpx.MockTransport(plat)))
    assert agente_plat.disponivel()
    e = agente_plat.investigar_agente(Lead("COOPERATIVA AGROPECUARIA VALE VERDE", "COOPVALE", "Sorriso", "MT", "JOAO"), 2000, True)
    assert pedidos[0]["usar_carteira"] is False and pedidos[0]["usar_conectores"] is False and pedidos[0]["usar_navegador"] is True
    assert "@" not in pedidos[0]["objetivo"]
    assert e["site_oficial"] == "https://coopvale.com.br" and e["telefone_comercial"]
    assert e["whatsapp_publico"] is None and e["linkedin_decisor"] is None      # vieram de página que não foi aberta
    assert e["porte_linkedin"] == "201-500" and e["porte_ate_limite"] == "sim" and e["confianca"] == "media"


def test_navegador_da_plat_aproveita_paginas_sem_resposta_final(monkeypatch, tmp_path):
    import httpx, json as J
    from bx.prospect import agente_plat
    from bx.prospect.enrich import Lead
    monkeypatch.setenv("BX_COFRE", str(tmp_path / "c.json"))
    from bx import cofre
    cofre.definir("binary_plat_key", "bx_chave_falsa_1234567890")

    def plat(req):
        evs = [{"passo": 1, "ferramenta": "navegador", "args": {"url": "https://www.cnpj.biz/amaggi"}, "resultado": "AMAGGI (65) 3333-4444"},
               {"passo": 2, "ferramenta": "navegador", "args": {"url": "https://www.amaggi.com.br/contato"},
                "resultado": "Amaggi · Sede Cuiabá · (65) 3645-5000 · siga https://br.linkedin.com/company/amaggi"},
               {"passo": 3, "texto": "CHAMAR: {...}", "ultimo": True}]
        return httpx.Response(200, text="".join(f"data: {J.dumps(e)}\n\n" for e in evs), headers={"content-type": "text/event-stream"})
    monkeypatch.setattr(agente_plat, "_http_factory", lambda: httpx.Client(transport=httpx.MockTransport(plat)))
    e = agente_plat.investigar_agente(Lead("AMAGGI EXPORTACAO E IMPORTACAO LTDA", "AMAGGI", "Cuiaba", "MT", None), 2000, False)
    assert e["site_oficial"] == "https://www.amaggi.com.br" and e["fontes"]["site_oficial"].endswith("/contato")
    assert e["telefone_comercial"] and "3645" in e["telefone_comercial"]           # do site, não do agregador
    assert e["linkedin_empresa"] == "https://br.linkedin.com/company/amaggi"


def test_conectores_da_plat_pelo_chat(app_client, monkeypatch, tmp_path):
    from bx import ia_geral as ia
    from bx.db.models import Workspace
    from bx.db.session import factory
    from bx.executor import binaryplat
    monkeypatch.setenv("BX_COFRE", str(tmp_path / "cofre.json"))
    chamadas = []

    class Plat:
        def _req(self, m, path, **kw):
            chamadas.append((m, path, kw.get("json")))
            if m == "POST" and path == "/tarefas":
                return {"id": f"tar_{len(chamadas)}", "status": "rodando"}
            if path.startswith("/tarefas/"):
                return {"status": "concluida", "texto": "3 e-mails não lidos de clientes", "custo_usd": 0.01}
            return {}
    monkeypatch.setattr(binaryplat.BinaryPlat, "do_ambiente", classmethod(lambda cls, http=None: Plat()))
    with factory()() as db:
        b = db.query(Workspace).filter_by(slug="binary").one()
        r = ia.executar(db, b, "dir@x", "binary_plat", {"acao": "pesquisar_web", "argumentos": {"objetivo": "preços da numes.ai"}})
        corpo = chamadas[-1][2]
        assert r["tarefa"] and corpo["usar_conectores"] is False and corpo["usar_carteira"] is False and corpo["tipo"] == "agente"
        t = ia.Turno()
        p = ia.executar(db, b, "dir@x", "propor", {"acao": "agente_plat", "argumentos": {"objetivo": "ler meus e-mails não lidos do Gmail",
                                                                                         "usar_conectores": True}, "resumo": "ler Gmail"}, turno=t)
        assert p["status"].startswith("aguardando") and len(chamadas) == 1          # conector só depois do Aprovar
        r = ia.aprovar(db, b, "dir@x", "director", t.artefatos[-1], [])
        corpo = chamadas[-1][2]
        assert r["tarefa"] and corpo["usar_conectores"] is True and corpo["usar_carteira"] is False
        v = ia.executar(db, b, "dir@x", "binary_plat", {"acao": "tarefa_ver", "argumentos": {"id": r["tarefa"]}})
        assert v["status"] == "concluida" and "e-mails" in v["texto"]
        with __import__("pytest").raises(PermissionError):
            ia.executar(db, b, "dir@x", "propor", {"acao": "agente_plat", "argumentos": {"objetivo": "pagar a fatura do servidor",
                                                                                         "usar_carteira": True}}, turno=ia.Turno())
        db.rollback()


def test_ligar_tudo_so_liga_o_que_tem_chave(app_client, tmp_path, monkeypatch):
    monkeypatch.setenv("BX_COFRE", str(tmp_path / "c.json"))
    from bx import cofre
    cofre.definir("chatwoot_token", "tok_chatwoot_falso_123456")
    d = login(app_client, "diretor@binaryxz.com")
    assert d.post("/api/w/binary/inicio/ligar-tudo", json={"confirmo": False}, headers=H).status_code == 422
    r = d.post("/api/w/binary/inicio/ligar-tudo", json={"confirmo": True}, headers=H)
    assert r.status_code == 200, r.text
    j = r.json()
    ligadas = set(j["ligadas"]) | set(j["ja_ligadas"])
    faltam = {f["integracao"] for f in j["faltam"]}
    assert "chatwoot" in ligadas and "email" in faltam and "email" not in ligadas
    assert "tok_chatwoot" not in r.text
    sdr = login(app_client, "leitor@binaryxz.com")
    assert sdr.post("/api/w/binary/inicio/ligar-tudo", json={"confirmo": True}, headers=H).status_code == 403


def test_receita_baixa_filtra_setores_e_importa(app_client, monkeypatch, tmp_path):
    """Receita simulada (WebDAV + Range): o sistema baixa, filtra Fintech e Agro na mesma passada e importa."""
    import io, re as _re, zipfile
    import httpx
    from bx.prospect import cnpj as C, receita
    from bx.db.models import ProspectLead, Workspace
    from bx.db.session import factory
    from bx import ia_sistema
    monkeypatch.setenv("BX_RECEITA_DIR", str(tmp_path / "rf"))

    def linha(campos, **v):
        return ";".join(f'"{v.get(c, "")}"' for c in campos)

    def zipar(nome, linhas):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr(nome.replace(".zip", ".CSV"), "\n".join(linhas).encode("latin-1"))
        return b.getvalue()

    E, EMP, SOC = C.CAMPOS_ESTAB, C.CAMPOS_EMPRESAS, C.CAMPOS_SOCIOS
    est = [linha(E, cnpj_basico="81111191", cnpj_ordem="0001", cnpj_dv="11", identificador_matriz_filial="1",
                 nome_fantasia="PAGFACIL PAGAMENTOS", situacao_cadastral="02", cnae_fiscal_principal="6201501",
                 uf="SP", municipio="7107", ddd_1="11", telefone_1="987654321", correio_eletronico="CONTATO@PAGFACIL.COM.BR"),
           linha(E, cnpj_basico="82222292", cnpj_ordem="0001", cnpj_dv="22", identificador_matriz_filial="1",
                 nome_fantasia="COOPERATIVA AGRO DO CERRADO", situacao_cadastral="02", cnae_fiscal_principal="4622200",
                 uf="MT", municipio="9067", ddd_1="65", telefone_1="36455000"),
           linha(E, cnpj_basico="83333393", cnpj_ordem="0001", cnpj_dv="33", identificador_matriz_filial="1",
                 nome_fantasia="PAGAMENTOS FECHADA", situacao_cadastral="08", uf="SP"),       # baixada: fora
           linha(E, cnpj_basico="84444494", cnpj_ordem="0001", cnpj_dv="44", identificador_matriz_filial="1",
                 nome_fantasia="PADARIA DO ZE", situacao_cadastral="02", cnae_fiscal_principal="1091102", uf="SP")]
    emp = [linha(EMP, cnpj_basico="81111191", razao_social="PAGFACIL INSTITUICAO DE PAGAMENTO LTDA", capital_social="100000,00"),
           linha(EMP, cnpj_basico="82222292", razao_social="COOPERATIVA AGROPECUARIA DO CERRADO", capital_social="2000000,00"),
           linha(EMP, cnpj_basico="84444494", razao_social="JOSE PADEIRO ME", capital_social="1000,00")]
    soc = [linha(SOC, cnpj_basico="81111191", identificador_socio="2", nome_socio_razao_social="MARIA SOCIA",
                 qualificacao_socio="49", data_entrada_sociedade="20200101")]
    arquivos = {}
    for i in range(10):
        arquivos[f"Estabelecimentos{i}.zip"] = zipar(f"E{i}.zip", est if i == 0 else [])
        arquivos[f"Empresas{i}.zip"] = zipar(f"M{i}.zip", emp if i == 0 else [])
        arquivos[f"Socios{i}.zip"] = zipar(f"S{i}.zip", soc if i == 0 else [])
    pedidos = []

    def receita_fake(req):
        assert req.headers["authorization"].startswith("Basic ")          # link público, sem chave nossa
        u = str(req.url)
        if req.method == "PROPFIND" and u.endswith("/CNPJ/"):
            return httpx.Response(207, text="".join(f"<d:response><d:href>/public.php/webdav/Dados/Cadastros/CNPJ/{m}/</d:href></d:response>"
                                                     for m in ("2026-11", "2026-12")))
        if req.method == "PROPFIND":
            return httpx.Response(207, text="".join(
                f"<d:response><d:href>/x/CNPJ/2026-12/{n}</d:href><d:getcontentlength>{len(b)}</d:getcontentlength></d:response>"
                for n, b in arquivos.items()))
        nome = u.rsplit("/", 1)[-1]
        b = arquivos[nome]
        ini = int(_re.search(r"bytes=(\d+)-", req.headers.get("range", "bytes=0-")).group(1))
        pedidos.append(nome)
        if nome == "Estabelecimentos0.zip" and ini == 0:          # cai no meio na 1ª vez: tem que retomar
            return httpx.Response(200, content=b[: len(b) // 2])
        return httpx.Response(206 if ini else 200, content=b[ini:])
    monkeypatch.setattr(receita, "_http_factory",
                        lambda: httpx.Client(auth=(receita.COMPARTILHAMENTO, ""), transport=httpx.MockTransport(receita_fake)))
    monkeypatch.setattr(receita.time, "sleep", lambda s: None)
    e = receita.iniciar("binary", "dir@x", None, ["fintech", "agro"], 100, sincrono=True)
    assert e["fase"] == "concluido", e.get("erro")
    assert e["mes"] == "2026-12" and pedidos.count("Estabelecimentos0.zip") == 2
    with factory()() as db:
        ws = db.query(Workspace).filter_by(slug="binary").one()
        leads = {l.cnpj: l for l in db.query(ProspectLead).filter_by(workspace_id=ws.id).filter(
            ProspectLead.cnpj.in_(["81111191000111", "82222292000122", "83333393000133", "84444494000144"]))}
    assert set(leads) == {"81111191000111", "82222292000122"}
    assert leads["81111191000111"].vertical == "fintech" and leads["81111191000111"].decisor_nome == "MARIA SOCIA"
    assert leads["81111191000111"].phone_e164 and leads["82222292000122"].vertical == "agro"
    assert not list((tmp_path / "rf").glob("*.zip")) and not list((tmp_path / "rf").glob("candidatos_*"))
    d = login(app_client, "diretor@binaryxz.com")
    st = d.get("/api/w/binary/receita/estado").json()
    assert st["fase"] == "concluido" and st["resultado"]["fintech"]["importados"] == 1 and "MARIA" not in str(st)
    assert ia_sistema.faixa("POST", "receita/baixar") == "direta" and ia_sistema.faixa("GET", "receita/estado") == "ler"
    leitor = login(app_client, "leitor@binaryxz.com")
    assert leitor.post("/api/w/binary/receita/baixar", json={}, headers=H).status_code == 403


def test_rotina_da_receita_so_no_workspace_certo_e_respeita_kill_switch(app_client, monkeypatch, tmp_path):
    from bx.prospect import receita
    from bx.db.models import KillSwitchRow, Workspace
    from bx.db.session import factory
    from bx.settings import get_settings
    monkeypatch.setenv("BX_RECEITA_DIR", str(tmp_path / "rf"))
    monkeypatch.setattr(get_settings(), "env", "homolog")
    chamadas = []
    monkeypatch.setattr(receita, "meses", lambda http: ["2026-12"])
    monkeypatch.setattr(receita, "iniciar", lambda *a, **k: chamadas.append(a) or {})
    with factory()() as db:
        b = db.query(Workspace).filter_by(slug="binary").one()
        core = db.query(Workspace).filter_by(slug="core").one()
        for k in db.query(KillSwitchRow).filter_by(workspace_id=b.id, released_at=None):
            k.released_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
        db.flush()
        receita.talvez_automatico(db, core)
        assert chamadas == []                                   # Core fora
        receita.talvez_automatico(db, b)
        assert chamadas and chamadas[0][0] == "binary" and chamadas[0][2] == "2026-12"
        receita.talvez_automatico(db, b)
        assert len(chamadas) == 1                               # no máximo a cada 12 h
        db.rollback()


def test_agente_enriquece_revezando_os_setores(app_client, monkeypatch, tmp_path):
    from bx.prospect import receita, service as S
    from bx.db.models import Workspace
    from bx.db.session import factory
    monkeypatch.setenv("BX_RECEITA_DIR", str(tmp_path / "rf"))
    monkeypatch.setattr(receita, "INTERVALO_ENRIQ_S", 0)
    vistos = []
    monkeypatch.setattr(S, "enriquecer", lambda db, ws, sf, vertical=None, **k: vistos.append(vertical) or {"enriquecidos": 2, "vertical": vertical})
    with factory()() as db:
        b = db.query(Workspace).filter_by(slug="binary").one()
        for _ in range(4):
            receita.talvez_enriquecer(db, b, sincrono=True)
    assert vistos == ["fintech", "agro", "retail", "fintech"]
    assert receita.rotina_estado()["por_setor"]["agro"]["enriquecidos"] == 2


def test_ja_chamamos_cruza_todos_os_canais_e_apollo(app_client, monkeypatch, tmp_path):
    import httpx
    from datetime import datetime, timezone
    from bx import cofre
    from bx.db.models import Conversation, Person, ProspectLead, ScanSnapshot, Workspace
    from bx.db.session import factory
    from bx.prospect import apollo, receita
    monkeypatch.setenv("BX_COFRE", str(tmp_path / "c.json"))
    monkeypatch.setenv("BX_RECEITA_DIR", str(tmp_path / "rf"))
    cofre.definir("apollo_key", "chave_apollo_de_teste_123")
    agora = datetime.now(timezone.utc)

    def apollo_fake(req):
        assert req.headers["x-api-key"] == "chave_apollo_de_teste_123"
        if req.url.path.endswith("contacts/search"):
            return httpx.Response(200, json={"pagination": {"total_pages": 1, "total_entries": 1}, "contacts": [{
                "name": "Ana Apollo", "title": "CEO", "email": "ana@terceira.com.br", "linkedin_url": "https://linkedin.com/in/ana",
                "organization_name": "Terceira Pagamentos", "organization": {"primary_domain": "terceira.com.br"},
                "phone_numbers": [], "emailer_campaign_ids": ["camp1"], "last_activity_date": "2026-11-20"}]})
        return httpx.Response(200, json={"pagination": {"total_pages": 1}, "accounts": []})
    monkeypatch.setattr(apollo, "_http_factory", lambda: httpx.Client(transport=httpx.MockTransport(apollo_fake)))
    assert apollo.verificar() == {"ok": True, "contatos": 1}

    with factory()() as db:
        b = db.query(Workspace).filter_by(slug="binary").one()
        p = Person(workspace_id=b.id, name="Contato", phone_e164="+5511912340001")
        db.add(p)
        db.flush()
        db.add(Conversation(workspace_id=b.id, person_id=p.id, channel="whatsapp", system="chatwoot", last_outbound_at=agora))
        db.add(ScanSnapshot(workspace_id=b.id, source="x", window_days=30, generated_at=agora, created_by="t", summary={},
                            conversations=[{"account_id": 3, "email": "oi@segunda.com.br", "iniciada_por": "nos", "historico": []}]))
        base = dict(workspace_id=b.id, vertical="fintech", motivo_match="cnae", stage="validado", match_cnae=0.5)
        db.add_all([
            ProspectLead(cnpj="91000000000101", razao_social="PRIMEIRA PAGAMENTOS LTDA", phone_e164="+5511912340001",
                         phones=[{"e164": "+551112340001"}], **base),                                     # WhatsApp (sem/ com 9)
            ProspectLead(cnpj="91000000000202", razao_social="SEGUNDA PAG LTDA", email="oi@segunda.com.br", phones=[], **base),
            ProspectLead(cnpj="91000000000303", razao_social="TERCEIRA PAGAMENTOS LTDA", phones=[], **base),  # Apollo
            ProspectLead(cnpj="91000000000404", razao_social="QUARTA NUNCA CHAMADA LTDA", phones=[], **base)])
        db.commit()
    d = login(app_client, "diretor@binaryxz.com")
    r = d.post("/api/w/binary/apollo/sincronizar", headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["em_sequencia"] == 1 and r.json()["ja_chamados"] >= 3
    assert "ana@" not in receita.apollo_path().read_text()                         # e-mail só como hash
    itens = {l["cnpj"]: l for l in d.get("/api/w/binary/prospect/leads?vertical=fintech&limite=200&q=9100000000").json()["itens"]}
    assert itens["91000000000101"]["ja_chamado"] and "Chatwoot" in itens["91000000000101"]["ja_chamado_onde"]
    assert itens["91000000000202"]["ja_chamado"] and "conta 3" in itens["91000000000202"]["ja_chamado_onde"]
    assert itens["91000000000303"]["ja_chamado"] and "Apollo" in itens["91000000000303"]["ja_chamado_onde"]
    assert not itens["91000000000404"]["ja_chamado"]
    nunca = d.get("/api/w/binary/prospect/leads?vertical=fintech&chamado=false&limite=200&q=9100000000").json()["itens"]
    assert [l["cnpj"] for l in nunca] == ["91000000000404"]
    det = d.get(f"/api/w/binary/prospect/leads/{itens['91000000000303']['id']}").json()
    assert det["historico"]["apollo"]["cargo"] == "CEO" and any("já chamado" in x for x in det["score_reasons"])


def test_conferencia_mostra_o_que_foi_importado_sem_valores(app_client, tmp_path, monkeypatch):
    monkeypatch.setenv("BX_COFRE", str(tmp_path / "c.json"))
    from bx import cofre
    cofre.definir("chatwoot_token", "tok_conferencia_123456")
    d = login(app_client, "diretor@binaryxz.com")
    r = d.get("/api/w/binary/inicio/conferencia")
    assert r.status_code == 200, r.text
    j = r.json()
    ch = {c["nome"]: c for c in j["chaves"]}
    assert ch["chatwoot_token"]["guardada"] and not ch["apollo_key"]["guardada"] and j["chaves_esperadas"] == 21
    assert "tok_conferencia" not in r.text and {v["code"] for v in j["verticais"]}
    assert login(app_client, "leitor@binaryxz.com").get("/api/w/binary/inicio/conferencia").status_code == 403
