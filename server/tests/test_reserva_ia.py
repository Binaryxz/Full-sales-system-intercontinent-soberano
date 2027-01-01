"""Chave da Binary plat recusada: a rotina e a IA Geral seguem no Opus; sem Opus, o aviso é claro."""
from types import SimpleNamespace as NS

import httpx
import pytest


@pytest.fixture(autouse=True)
def _estado_limpo():
    from bx.executor import binaryplat as bp
    bp.ULTIMA.update(em=0.0, ok=True, erro="")
    bp.MUDOS.clear()
    yield
    bp.MUDOS.clear()
    bp.ULTIMA.update(em=0.0, ok=True, erro="")


def _plat(status=401, key="k"):
    from bx.executor.binaryplat import BinaryPlat
    return BinaryPlat("https://plat/v1", key, "m", httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(status, json={"detail": {"code": "unauthorized"}}))))


def _opus(visto, stop="end_turn", texto="resposta do opus"):
    def create(**kw):
        visto.append(kw)
        return NS(content=[NS(type="text", text=texto)], stop_reason=stop)
    return lambda chave: NS(beta=NS(messages=NS(create=create)))


def test_rascunho_segue_no_opus_e_mascara(monkeypatch):
    from bx import cofre
    from bx.executor import binaryplat as bp
    visto = []
    monkeypatch.setattr(cofre, "get", lambda n: "sk" if n == "anthropic_key" else None)
    monkeypatch.setattr(bp, "_opus_factory", _opus(visto))
    for p in (_plat(), _plat(503), _plat(key="")):
        assert p.chat("s", "meu fone 11 98765-4321") == "resposta do opus" and "opus" in p.model
    assert "98765" not in str(visto)
    monkeypatch.setattr(bp, "_opus_factory", _opus([], stop="refusal"))
    with pytest.raises(bp.BinaryPlatErro):
        _plat().chat("s", "u")
    monkeypatch.setattr(cofre, "get", lambda n: None)
    with pytest.raises(bp.BinaryPlatErro, match="401"):
        _plat().chat("s", "u")


@pytest.mark.parametrize("stream", [True, False])
def test_ia_geral_avisa_chave_recusada(stream):
    from bx import ia_geral as ia
    m = ia.BinaryMotor(_plat(), "m")
    m.usar_stream = stream
    with pytest.raises(ia.IAIndisponivel, match="recusou a chave"):
        ia._chamar(m, dict(system="s", messages=[{"role": "user", "content": "oi"}], max_tokens=50), lambda e: None)


def test_cofre_testa_a_chave_da_plat():
    from bx import cofre
    r = lambda st: cofre.validar("binary_plat_key", "x" * 20, httpx.Client(transport=httpx.MockTransport(lambda q: httpx.Response(st))))   # noqa: E731
    assert r(401) is False and r(200) is True and r(503) is None


def test_saude_diz_a_verdade(monkeypatch):
    from bx import cofre, ia_saude as sa
    st = {"plat": 401, "opus": (400, "Your credit balance is too low")}

    def f(r):
        return httpx.Response(st["plat"]) if "anthropic" not in r.url.host else httpx.Response(st["opus"][0], text=st["opus"][1])
    monkeypatch.setattr(sa, "_http_factory", lambda: httpx.Client(transport=httpx.MockTransport(f)))
    monkeypatch.setattr(cofre, "get", lambda n: None if n.endswith("url") else "chave-" + n)
    sa._cache.clear()
    assert sa.plat()[0] is False and "recusou" in sa.plat()[1] and "sem crédito" in sa.opus()[1]
    st.update(plat=200, opus=(200, "{}"))
    sa._cache.clear()
    assert sa.plat()[0] and sa.opus()[0]
    sa._cache.clear()


def test_plat_que_so_manda_keepalive_nao_trava(monkeypatch):
    import time
    from bx.executor import binaryplat as bp

    class Lento(httpx.SyncByteStream):
        def __iter__(self):
            for _ in range(200):
                time.sleep(0.02)
                yield b" "
    monkeypatch.setattr(bp, "PRAZO", 0.2)
    p = bp.BinaryPlat("https://plat/v1", "k", "m", httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, stream=Lento()))))
    a = time.monotonic()
    with pytest.raises(bp.BinaryPlatErro, match="504"):
        p._req("POST", "/chat/completions", json={})
    assert time.monotonic() - a < 1.5
    bom = bp.BinaryPlat("https://plat/v1", "k", "m", httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=b'  {"choices":[{"message":{"content":"ok"}}]}'))))
    assert bom._chat("s", "u", 10, None) == "ok"


@pytest.mark.parametrize("stream", [True, False])
def test_modelo_baixando_usa_outro_da_plat(stream):
    import json
    from bx import ia_geral as ia
    from bx.executor.binaryplat import BinaryPlat
    prontos = {"qwen3.8-binary-27b"}

    def f(r):
        m = json.loads(r.content)["model"]
        if m not in prontos:
            return httpx.Response(503, json={"detail": {"code": "model_loading", "message": f"{m}: baixando 20%"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "sou o " + m}}]})
    p = BinaryPlat("https://plat/v1", "k", "qwen3.6-binary-35b-a3b", httpx.Client(transport=httpx.MockTransport(f)))
    assert p.chat("s", "u") == "sou o qwen3.8-binary-27b" and p.model == "qwen3.8-binary-27b"
    m = ia.BinaryMotor(p, "qwen3.6-binary-35b-a3b")
    m.usar_stream = stream
    kw = dict(system="s", messages=[{"role": "user", "content": "oi"}], max_tokens=50)
    assert "27b" in str(ia._chamar(m, kw, lambda e: None).content[0].text)
    prontos.clear()
    with pytest.raises(ia.IAIndisponivel, match="baixando"):
        ia._chamar(m, kw, lambda e: None)


def test_core_nao_manda_dado_para_a_plat(monkeypatch):
    from bx import cofre
    from bx.executor import binaryplat as bp
    pedidos, visto = [], []

    def f(r):
        pedidos.append(r.url.path)
        return httpx.Response(200, json={"choices": [{"message": {"content": "plat"}}]})
    p = lambda: bp.BinaryPlat("https://plat/v1", "k", "m", httpx.Client(transport=httpx.MockTransport(f)))   # noqa: E731
    assert bp.governar(p(), NS(slug="binary")).chat("s", "u") == "plat" and len(pedidos) == 1
    monkeypatch.setattr(cofre, "get", lambda n: "sk" if n == "anthropic_key" else None)
    monkeypatch.setattr(bp, "_opus_factory", _opus(visto))
    assert bp.governar(p(), NS(slug="core")).chat("s", "u") == "resposta do opus" and len(pedidos) == 1
    monkeypatch.setattr(cofre, "get", lambda n: None)
    with pytest.raises(bp.BinaryPlatErro, match="regra do dono"):
        bp.governar(p(), NS(slug="core")).chat("s", "u")
    assert len(pedidos) == 1


def test_tela_inicial_nao_diz_pronto_com_a_plat_muda(monkeypatch):
    from bx import cofre, ia_saude as sa
    from bx.executor import binaryplat as bp
    monkeypatch.setattr(sa, "_http_factory", lambda: httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))))
    monkeypatch.setattr(cofre, "get", lambda n: None if n.endswith("url") else "chave-" + n)
    sa._cache.clear()
    with pytest.raises(bp.BinaryPlatErro):
        _plat(504)._req("POST", "/chat/completions", json={})
    ok, txt = sa.plat()
    assert not ok and "não escreveu" in txt
    bp.ULTIMA.update(ok=True)
    assert sa.plat()[0]
    sa._cache.clear()


def test_modelo_mudo_da_lugar_a_outro_e_e_evitado(monkeypatch):
    import json
    from bx.executor import binaryplat as bp
    pedidos = []

    def f(r):
        m = json.loads(r.content)["model"]
        pedidos.append(m)
        if "35b" in m:
            return httpx.Response(504)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok " + m}}]})
    p = lambda: bp.BinaryPlat("https://plat/v1", "k", bp.MODELOS_PLAT[0], httpx.Client(transport=httpx.MockTransport(f)))   # noqa: E731
    assert "coder" in p().chat("s", "u") and len(pedidos) == 2
    assert "coder" in p().chat("s", "u") and len(pedidos) == 3      # o mudo nem é tentado de novo
    assert bp.ULTIMA["ok"]
