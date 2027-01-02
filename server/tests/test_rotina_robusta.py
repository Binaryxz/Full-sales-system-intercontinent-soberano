"""Falhas achadas no ensaio real: pauta em formato inesperado, relatório com número inventado e caixa de e-mail não lida."""
from datetime import datetime
from types import SimpleNamespace as N

import httpx
import pytest

from bx.executor import chatwoot_vivo as v
from bx.executor import service as s


@pytest.mark.parametrize("t,n", [
    ('[{"tema":"a"},{"tema":"b"}]', 2), ('```json\n{"tema":"a","gancho":"[x]"}\n```', 1),
    ('{"tema":"a"}\n{"tema":"b"}', 2), ('{"pautas":[{"tema":"a"}]}', 1), ('Segue [hoje]: [{"tema":"a"}]', 1)])
def test_pautas_em_qualquer_formato(t, n):
    assert len(s._lista_json(t)) == n


def test_pautas_sem_json_e_erro():
    with pytest.raises(ValueError):
        s._lista_json("não consigo fazer isso")


def _ctx(resposta, pedidos):
    def chat(*a):
        pedidos.append(a)
        return resposta
    return N(db=N(execute=lambda q: N(all=lambda: [])), ws=N(id=1), a={"id": "x", "nome": "X"}, modo="on", run=N(erro=None),
             plat=N(chat=chat), agora=datetime(2027, 1, 4))


def _m(nome, valor, alvo, st):
    return {"metrica": nome, "valor": valor, "alvo": alvo, "direcao": "min", "status": st}


def test_relatorio_nao_inventa_medicao(monkeypatch):
    monkeypatch.setattr(s, "placar", lambda *a: [_m("reunioes", None, 3, "sem_dado")])
    p = []
    st, r = s._relatorio(_ctx("Tudo dentro da meta, 3 reuniões.", p))
    assert r["texto"] == "Sem medição: reunioes." and not p   # a IA nem é chamada
    monkeypatch.setattr(s, "placar", lambda *a: [_m("reunioes", 1, 3, "fora"), _m("lidos", None, 700, "sem_dado")])
    st, r = s._relatorio(_ctx("Foram 9 reuniões.", p))
    assert "reunioes 1 (meta ≥ 3)" in r["texto"] and "9" not in r["texto"]
    st, r = s._relatorio(_ctx("Ligar para quem pediu horário.", p))
    assert r["texto"].endswith("Para amanhã: Ligar para quem pediu horário.")


def test_caixas_do_canal_ao_vivo_e_isoladas():
    def h(req):
        assert req.method == "GET" and "/accounts/9/" not in req.url.path
        return httpx.Response(200, json={"payload": [{"id": 35, "channel_type": "Channel::Email"}, {"id": 111, "channel_type": "Channel::Whatsapp"}]})
    http = httpx.Client(transport=httpx.MockTransport(h), base_url="https://x")
    assert v.caixas_do_canal(N(slug="binary"), [2, 9], ["Email"], http) == {"2": [35]}


@pytest.mark.parametrize("e,sim", [("no-reply@x.com", 1), ("mailer-daemon@x.com", 1), ("newsletter@x.com", 1), ("joao.noreira@x.com", 0),
                                   ("maria@support.com", 0)])
def test_email_de_maquina_nao_vira_rascunho(e, sim):
    assert bool(v._MAQUINA.search(e)) == bool(sim)
