"""Importação única da operação: um zip, tudo no lugar, sem duplicar, sem vazar valor e sem misturar workspaces."""
import io
import json
import zipfile

from sqlalchemy import select

from tests.test_api import H, app_client, login  # noqa: F401


def _super(valor: bool):
    from bx.db.models import User
    from bx.db.session import factory
    with factory()() as db:
        u = db.scalar(select(User).where(User.email == "diretor@binaryxz.com"))
        antes, u.is_superadmin = u.is_superadmin, valor
        db.commit()
        return antes


def _zip() -> bytes:
    from bx.policy.suppression import key_hash
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("chaves.env", "CHATWOOT_API_TOKEN=tokVelhoNaoPodeTrocar99\nAPOLLO_API_KEY=apolloNova1234567890\n")
        z.writestr("conhecimento/b.json", json.dumps({"workspace": "binary", "versao": "t-tudo", "verticais": {"fintech": {
            "rotina": "# Rotina original de teste\nrodada de respostas de hora em hora",
            "aprendizados": [["mensagem", "aprendizado único do importar tudo", {}]]}}}))
        z.writestr("conhecimento/c.json", json.dumps({"workspace": "core", "versao": "t-tudo", "verticais": {"core": {
            "aprendizados": [["mensagem", "aprendizado só da core no importar tudo", {}]]}}}))
        z.writestr("operacao.json", json.dumps({"binary": {
            "chamados": [[key_hash("+5511988887001"), "2026-12-10", "WhatsApp (operação)"]],
            "bloqueios": [[key_hash("+5511988887002"), "•••7002", "recusou"]]}}))
        z.writestr("ignorado.sh", "echo membro desconhecido")
    return buf.getvalue()


def test_importar_tudo_um_arquivo_so(app_client, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("BX_COFRE", str(tmp_path / "c.json"))
    monkeypatch.setenv("BX_RECEITA_DIR", str(tmp_path / "rec"))
    from bx import cofre, importar_tudo as it
    from bx.api import cofre as cofre_api, importar_tudo as rota
    from bx.db.models import Learning, Workspace
    from bx.db.session import factory
    from bx.prospect import contatos
    monkeypatch.setattr(rota, "_sincrono", True)
    monkeypatch.setattr(cofre, "validar", lambda *a, **k: None)
    monkeypatch.setattr(cofre_api, "_http_factory", lambda: None)
    cofre.definir("chatwoot_token", "tokBoaQueJaPassou12345")
    cofre.marcar_teste("chatwoot_token", True)
    dados = _zip()
    assert "ignorado.sh" not in it.abrir(dados)

    def enviar(c, b=dados):
        return c.post("/api/importar-tudo", files={"arquivo": ("tudo.zip", b, "application/zip")}, headers=H)

    d = login(app_client, "diretor@binaryxz.com")
    antes = _super(True)
    try:
        r = enviar(d)
        assert r.status_code == 200, r.text
        assert [(p["nome"], p["status"]) for p in r.json()["partes"]] == [
            ("Chaves", "ok"), ("Rotinas, aprendizados e placares", "ok"), ("Já chamados e bloqueios", "ok")], r.text
        assert "tokBoa" not in r.text and "apolloNova" not in r.text
        # chave já testada fica; a que faltava entra
        assert cofre.get("chatwoot_token") == "tokBoaQueJaPassou12345" and cofre.get("apollo_key") == "apolloNova1234567890"
        rot = d.get("/api/w/binary/verticais/fintech").json()["rotina"]
        assert rot["texto"].startswith("# Rotina original de teste") and "\n---\n" in rot["texto"]
        # de novo: nada duplica
        r2 = enviar(d).json()
        assert r2["partes"][1]["resultado"]["rotinas"] == 0 and r2["partes"][2]["resultado"]["bloqueios_novos"] == 0
        assert d.get("/api/w/binary/verticais/fintech").json()["rotina"]["versao"] == rot["versao"]
        with factory()() as db:
            ws = db.scalar(select(Workspace).where(Workspace.slug == "binary"))
            assert not db.scalar(select(Learning).where(Learning.workspace_id == ws.id, Learning.texto.like("%só da core no importar%")))

            class L:   # mesmo número sem o 9: ainda reconhece
                id, email, phones, enrichment, razao_social, nome_fantasia = "x", None, [], {}, None, None
                phone_e164 = "+551188887001"
            assert contatos.checar(L, contatos.indice(db, ws))["chamado"]
        assert enviar(d, b"nada").status_code == 422
    finally:
        _super(antes)
    assert enviar(login(app_client, "leitor@binaryxz.com")).status_code == 403


def test_arquivo_grande_passa_so_logado_e_so_nas_rotas_de_arquivo(app_client):  # noqa: F811
    grande = b"x" * 1_500_000
    d = login(app_client, "diretor@binaryxz.com")
    arq = {"arquivo": ("h.zip", grande, "application/zip")}
    assert d.post("/api/w/binary/verticais/fintech/importar", files={"arquivos": ("h.txt", grande, "text/plain")}, headers=H).status_code != 413
    assert d.post("/api/w/binary/verticais/pacote", content=grande, headers=H).status_code == 413
    d.cookies.clear()
    assert d.post("/api/importar-tudo", files=arq, headers=H).status_code == 401


def test_sessao_em_uso_renova_mas_vencida_nao_volta(app_client):  # noqa: F811
    from datetime import datetime, timedelta, timezone
    from bx.auth.core import COOKIE, token_hash
    from bx.db.models import Session
    from bx.db.session import factory
    d = login(app_client, "diretor@binaryxz.com")
    tok = d.cookies.get(COOKIE)

    def ajustar(**kw):
        with factory()() as db:
            s = db.scalar(select(Session).where(Session.token_hash == token_hash(tok)))
            for k, v in kw.items():
                setattr(s, k, v)
            db.commit()
            return s.expires_at
    agora = datetime.now(timezone.utc)
    assert "set-cookie" not in d.get("/api/me").headers                      # recém-logado: nada a renovar
    ajustar(expires_at=agora + timedelta(hours=1))
    ck = d.get("/api/me").headers["set-cookie"].lower()
    assert "httponly" in ck and "samesite=strict" in ck
    assert ajustar() > agora + timedelta(hours=11)
    ajustar(created_at=agora - timedelta(days=7), expires_at=agora + timedelta(hours=1))
    assert "set-cookie" not in d.get("/api/me").headers                      # teto de 7 dias desde o login
    ajustar(created_at=agora, expires_at=agora - timedelta(minutes=1))
    assert d.get("/api/me").status_code == 401 and d.get("/api/me").status_code == 401
