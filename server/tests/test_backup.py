"""Backup: copia, confere, cifra, manda só para a própria caixa e restaura sem religar envio."""
import json
import os
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select, text

from tests.test_api import H, app_client, login  # noqa: F401
from tests.test_importar_tudo import _super


@pytest.fixture()
def c(app_client, tmp_path, monkeypatch):  # noqa: F811
    from bx import email_zoho
    from bx.api import backup as rota
    monkeypatch.setenv("BX_COFRE", str(tmp_path / "c.json"))
    monkeypatch.setenv("BX_BACKUP_DIR", str(tmp_path / "bk"))
    monkeypatch.setattr(rota, "_sincrono", True)
    email_zoho._cache.clear()
    antes = _super(True)
    yield login(app_client, "diretor@binaryxz.com")
    _super(antes)
    email_zoho._cache.clear()


def _zoho(monkeypatch, caixa, falha=False):
    from bx import cofre, email_zoho
    for n in ("zoho_client_id", "zoho_client_secret", "zoho_refresh_token"):
        cofre.definir(n, "valor-de-teste-123456")

    def h(req):
        p = req.url.path
        if p.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t"})
        if p == "/api/accounts":
            return httpx.Response(200, json={"data": [{"accountId": "1", "primaryEmailAddress": "dono@exemplo.com"}]})
        if p.endswith("/attachments"):
            if falha:
                return httpx.Response(500, json={})
            caixa.append(req.read())
            return httpx.Response(200, json={"data": [{"storeName": "s", "attachmentPath": "/p", "attachmentName": "a"}]})
        caixa.append(json.loads(req.read()))
        return httpx.Response(200, json={"status": {"code": 200}})
    monkeypatch.setattr(email_zoho, "_http_factory", lambda: httpx.Client(transport=httpx.MockTransport(h)))


def test_so_superadmin(c):
    _super(False)
    for m, r in (("get", "/api/backup"), ("post", "/api/backup"), ("post", "/api/backup/ligar-fora"), ("get", "/api/backup/baixar")):
        assert getattr(c, m)(r, headers=H).status_code == 403, r
    assert c.post("/api/backup/restaurar", headers=H, files={"arquivos": ("a", b"x")}, data={"confirmo": "RESTAURAR"}).status_code == 403
    _super(True)


def test_copia_guarda_sete_e_nao_leva_sessao(c, tmp_path):
    from bx import backup as b
    (tmp_path / "bk").mkdir()
    for d in range(10, 19):
        (tmp_path / "bk" / f"bx-202501{d}-000000.dump").write_bytes(b"velho")
    r = c.post("/api/backup", headers=H).json()
    assert r["erro"] is None and len(r["copias"]) == 7 and r["copias"][0]["bytes"] > 10_000
    arq = b.copias()[0]
    assert oct(arq.stat().st_mode)[-3:] == "600"
    sql = tmp_path / "x.sql"
    b._rodar("pg_restore", ["-f", str(sql), str(arq)])
    s = sql.read_text()
    assert "COPY public.app_user" in s and "COPY public.user_session" not in s
    assert not b.vencido() and b.vencido(datetime.now(timezone.utc) + timedelta(hours=25))


def test_falha_aparece_e_nao_derruba(c, monkeypatch):
    from bx import backup as b
    monkeypatch.setattr(b, "_bin", lambda n: "/bin/false")
    r = c.post("/api/backup", headers=H)
    assert r.status_code == 200 and r.json()["erro"] and not r.json()["copias"]
    it = next(i for i in c.get("/api/w/binary/inicio").json()["itens"] if i["id"] == "backup")
    assert it["estado"] == "atencao"


def test_cifra_recusa_codigo_errado_e_arquivo_mexido():
    from bx import backup as b
    cod = b.novo_codigo()
    z = b.cifrar(b"PGDMP segredo", cod)
    assert b"segredo" not in z and b.decifrar(z, cod.lower().replace("-", " ")) == b"PGDMP segredo"
    for dados, k in ((z, b.novo_codigo()), (z[:-1], cod), (z[:40] + b"!" + z[41:], cod)):
        with pytest.raises(b.BackupErro):
            b.decifrar(dados, k)


def test_copia_de_fora_so_para_a_propria_caixa_e_cifrada(c, monkeypatch):
    caixa = []
    assert c.post("/api/backup/ligar-fora", headers=H).status_code == 409   # sem Zoho
    _zoho(monkeypatch, caixa)
    r = c.post("/api/backup/ligar-fora", headers=H).json()
    assert len(r["codigo"].replace("-", "")) == 32 and r["fora_em"] and not r["fora_erro"]
    anexo, msg = caixa
    assert b"BXBK1" in anexo and b"PGDMP" not in anexo
    assert msg["toAddress"] == msg["fromAddress"] == "dono@exemplo.com" and r["codigo"] not in json.dumps(msg)
    assert "codigo" not in c.get("/api/backup").json() and r["codigo"] not in c.get("/api/cofre").text
    assert c.post("/api/backup/ligar-fora", headers=H).status_code == 409
    _zoho(monkeypatch, caixa, falha=True)
    r = c.post("/api/backup", headers=H).json()
    assert r["erro"] is None and "500" in r["fora_erro"]


def test_restaura_em_partes_e_deixa_envio_desligado(c, monkeypatch):
    from bx import backup as b
    from bx.db.models import ExecAction, IntegrationSetting, Workspace
    from bx.db.session import factory
    _zoho(monkeypatch, [])
    with factory()() as db:
        ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
        db.add(ExecAction(workspace_id=ws.id, atuacao="bk", tipo="mensagem", risco="R2", conteudo={"texto": "x"}, status="aprovado"))
        i = db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id, IntegrationSetting.integration == "chatwoot"))
        i.mode, iid = "on", i.id
        db.commit()
    cod = c.post("/api/backup/ligar-fora", headers=H).json()["codigo"]
    with factory()() as db:   # o que existe só depois da cópia tem de sumir, inclusive tabela nova
        db.add(ExecAction(workspace_id=ws.id, atuacao="bk2", tipo="mensagem", risco="R2", conteudo={}, status="aprovado"))
        db.execute(text("create table so_na_versao_nova (id int)"))
        db.commit()
    z = c.get("/api/backup/baixar").content
    m = len(z) // 2
    p1, p2 = ("bx-1.parte01de02.bxb", z[:m]), ("bx-1.parte02de02.bxb", z[m:])

    def manda(arqs, codigo=cod, conf="RESTAURAR"):
        return c.post("/api/backup/restaurar", headers=H, files=[("arquivos", a) for a in arqs], data={"codigo": codigo, "confirmo": conf})
    assert manda([p1, p2], conf="sim").status_code == 422
    assert manda([p1]).status_code == 422
    assert manda([p1, p2], codigo=b.novo_codigo()).status_code == 422
    with factory()() as db:
        assert db.scalar(select(ExecAction).where(ExecAction.atuacao == "bk2"))   # recusas não mexem em nada
    r = manda([p2, p1])   # fora de ordem de propósito
    assert r.status_code == 200, r.text
    with factory()() as db:
        assert db.scalar(select(ExecAction).where(ExecAction.atuacao == "bk2")) is None
        assert db.scalar(text("select to_regclass('public.so_na_versao_nova')")) is None
        assert db.scalar(select(ExecAction.status).where(ExecAction.atuacao == "bk")) == "expirado"
        assert db.get(IntegrationSetting, iid).mode == "dry_run"
        db.execute(text("delete from exec_action where atuacao='bk'"))
        db.commit()
    assert list(b.pasta().glob("antes-da-restauracao-*.dump")) and not (b.pasta() / "restaurar.sql").exists()
    assert c.get("/api/me").status_code == 401   # sessões não voltam
    login(c, "diretor@binaryxz.com")


def test_restauracao_que_falha_no_meio_nao_muda_o_banco(c, monkeypatch):
    from bx import backup as b
    from bx.db.models import User
    from bx.db.session import factory
    c.post("/api/backup", headers=H)
    monkeypatch.setattr(b, "TRAVAR", "select coluna_que_nao_existe")
    with pytest.raises(b.BackupErro):
        b.restaurar(b.copias()[0].read_bytes(), None)
    with factory()() as db:
        assert db.scalar(select(User).where(User.email == "diretor@binaryxz.com"))
    assert not os.path.exists(b.pasta() / "restaurar.tmp")
