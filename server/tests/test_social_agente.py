"""Posts do agente na tela Social: aprovar com edição, postar à mão, registrar. Sem fábrica."""
from sqlalchemy import select

from tests.test_api import H, app_client, login  # noqa: F401


def test_fila_de_posts_do_agente_sem_fabrica(app_client):  # noqa: F811
    from bx.db.models import ExecAction, Workspace
    from bx.db.session import factory
    with factory()() as db:
        ids = {}
        for slug in ("binary", "core"):
            ws = db.scalar(select(Workspace).where(Workspace.slug == slug))
            x = ExecAction(workspace_id=ws.id, atuacao="social_conteudo", tipo="post", risco="R3", destino_ref="marca:binaryxz-br",
                           status="aguardando_aprovacao", conteudo={"marca": "binaryxz-br", "tema": "Tema " + slug, "legenda": "Original", "cta": ["x"]})
            db.add(x)
            db.flush()
            ids[slug] = str(x.id)
        db.commit()
    d = login(app_client, "diretor@binaryxz.com")
    f = d.get("/api/w/binary/social/agente").json()
    assert [p["tema"] for p in f["aprovar"]] == ["Tema binary"] and f["aprovar"][0]["cta"] is None   # IA devolveu lista: não quebra a tela
    pub = f"/api/w/binary/social/agente/{ids['binary']}/publicado"
    assert d.post(pub, json={}, headers=H).status_code == 409                                      # sem aprovação não vale
    assert d.post(f"/api/w/binary/executor/outbox/{ids['binary']}/decisao", json={"aprovar": True, "texto": "Editada"}, headers=H).status_code == 200
    f = d.get("/api/w/binary/social/agente").json()
    assert not f["aprovar"] and f["prontos"][0]["legenda"] == "Editada"
    assert d.post(pub, json={"permalink": "javascript:alert(1)"}, headers=H).status_code == 422
    assert d.post(f"/api/w/binary/social/agente/{ids['core']}/publicado", json={}, headers=H).status_code == 404
    assert d.post(pub, json={"permalink": "https://www.instagram.com/p/abc/"}, headers=H).status_code == 200
    assert d.get("/api/w/binary/social/agente").json()["publicados"][0]["permalink"].endswith("/abc/")
    a = login(app_client, "leitor@binaryxz.com")
    assert a.get("/api/w/binary/social/agente").json()["pode_aprovar"] is False and a.post(pub, json={}, headers=H).status_code == 403
