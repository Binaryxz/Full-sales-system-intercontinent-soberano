"""Instagram: só publica post aprovado, a pedido de uma pessoa, uma vez só."""
import httpx
import pytest
from sqlalchemy import select

from tests.test_api import H, app_client, login  # noqa: F401

JPG = b"\xff\xd8\xff\xe0" + b"0" * 200


@pytest.fixture
def ig(app_client, monkeypatch, tmp_path):  # noqa: F811
    from bx.db.models import ExecAction, IntegrationSetting, User, Workspace
    from bx.db.session import factory
    from bx.social import instagram as mod
    monkeypatch.setenv("BX_SOCIAL_DIR", str(tmp_path / "s"))
    g = {"modo": "ok", "posts": [], "url": None, "publicado": False}

    def meta(req):
        assert "tok" not in str(req.url) and req.headers["authorization"] == "Bearer tok"
        p = req.url.path.removeprefix("/v25.0")
        if p == "/me/permissions":
            return httpx.Response(200, json={"data": [{"permission": x, "status": "granted"} for x in mod.PERMISSOES]})
        if p == "/me/accounts":
            return httpx.Response(200, json={"data": [{"name": "Pg", "instagram_business_account": {"id": "17841400000000001", "username": "marca"}}]})
        if p.endswith("/media_publish"):
            g["posts"].append(1)
            if g["modo"] == "perdeu":
                g["publicado"] = True
                raise httpx.ReadTimeout("x")
            return httpx.Response(200, json={"id": "m1"})
        if p.endswith("/media"):
            from urllib.parse import parse_qs
            g["url"] = parse_qs(req.content.decode())["image_url"][0]
            r = app_client.get("/api/publico/social/" + g["url"].rsplit("/", 1)[1])
            assert r.status_code == 200 and r.content == JPG                      # a Meta consegue baixar durante o envio
            return httpx.Response(400, json={"error": {"message": "imagem ruim"}}) if g["modo"] == "erro" else httpx.Response(200, json={"id": "c1"})
        if p == "/c1":
            return httpx.Response(200, json={"status_code": "PUBLISHED" if g["publicado"] else "FINISHED"})
        return httpx.Response(200, json={"permalink": "https://www.instagram.com/p/x/"})
    monkeypatch.setattr(mod, "_http_factory", lambda: httpx.Client(transport=httpx.MockTransport(meta)))
    monkeypatch.setattr(mod, "_token", lambda: "tok")
    monkeypatch.setattr(mod, "_espera", lambda s: None)
    with factory()() as db:
        ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
        for i in ("social", "instagram"):
            db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id, IntegrationSetting.integration == i)).mode = "on"
        db.scalar(select(User).where(User.email == "diretor@binaryxz.com")).is_superadmin = True
        x = ExecAction(workspace_id=ws.id, atuacao="social_conteudo", tipo="post", risco="R3", status="aguardando_aprovacao", conteudo={"marca": "binaryxz-br", "legenda": "L", "cta": "C"})
        db.add(x)
        db.commit()
        g["id"] = str(x.id)
    d = login(app_client, "diretor@binaryxz.com")
    g["d"], g["base"] = d, f"/api/w/binary/social/agente/{g['id']}"
    assert d.post("/api/w/binary/social/instagram/contas", json={"conta_id": "17841400000000001"}, headers=H).status_code == 200
    g["pub"] = lambda **k: d.post(g["base"] + "/instagram", json={"conta_id": "17841400000000001", "confirmo": True, **k}, headers=H)
    yield g


def _aprovar(g):
    assert g["d"].post(f"/api/w/binary/executor/outbox/{g['id']}/decisao", json={"aprovar": True}, headers=H).status_code == 200


def test_publica_so_aprovado_uma_vez(ig):
    d = ig["d"]
    assert d.post(ig["base"] + "/imagem", files={"arquivo": ("a.jpg", b"<svg/>", "image/jpeg")}, headers=H).status_code == 422
    assert d.post(ig["base"] + "/imagem", files={"arquivo": ("a.jpg", JPG, "image/jpeg")}, headers=H).json()["tem_imagem"]
    assert ig["pub"]().status_code == 409 and not ig["posts"]                      # sem aprovação
    _aprovar(ig)
    assert ig["pub"](confirmo=False).status_code == 422 and ig["pub"](conta_id="999999").status_code == 404
    r = ig["pub"]()
    assert r.status_code == 200 and r.json()["status"] == "enviado" and r.json()["permalink"].endswith("/x/"), r.text
    assert ig["pub"]().status_code == 409 and len(ig["posts"]) == 1
    assert d.get("/api/publico/social/" + ig["url"].rsplit("/", 1)[1]).status_code == 404     # o link público já sumiu


def test_resposta_perdida_confere_antes_de_repetir(ig):
    ig["d"].post(ig["base"] + "/imagem", files={"arquivo": ("a.jpg", JPG, "image/jpeg")}, headers=H)
    _aprovar(ig)
    ig["modo"] = "erro"
    assert ig["pub"]().status_code == 502 and not ig["posts"]
    ig["modo"] = "perdeu"
    assert ig["pub"]().status_code == 502 and len(ig["posts"]) == 1
    r = ig["pub"]()
    assert r.status_code == 200 and r.json()["status"] == "enviado" and len(ig["posts"]) == 1   # não postou de novo
