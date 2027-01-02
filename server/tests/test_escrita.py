"""O pedido de escrita leva só o que ensina a escrever, e nada inventado chega à fila."""
from types import SimpleNamespace as NS

import pytest

from bx.executor import escrita as e

ROTINA = """Nome: Rodadas
Cron: 47 9-21 * * 1-5
1) CAIXA 111: listar pendentes (pend111.py). RESPONDER (transcrever.py), seguindo o roteiro EM ORDEM: E1 qual solução → E2 confirmação + E3 prazo → E4 preço (Fintech OS a partir de R$ 30 mil; gateway a partir de R$ 17 mil) + E5 dois horários do suggest_time (agenda) → quem escolher: NÃO confirmar. Quem acha que é golpe: explicar com leveza quem somos.
3) DISPAROS: TETO_DIA=N bash SCRIPTS/cadeia_111.sh (lotes de 25).
- respostas_111 (rascunhar_respostas) · 30 · dias 1-5 · a cada 20 min
""" + "Rodar python3 SCRIPTS/x.py e gravar em lista.json.\n" * 80


def test_rotina_longa_vira_roteiro_sem_comando():
    r = e.rotina_curta(ROTINA)
    assert "E1 qual solução" in r and "R$ 17 mil" in r and "golpe" in r and len(r) <= e.LIMITE_ROTINA
    for x in (".py", ".sh", "TETO", "suggest_time", "dois horários", "dias 1-5"):
        assert x not in r
    assert e.rotina_curta("Fale com calma. Rode x.py.") == "Fale com calma. Rode x.py."       # rotina curta do dono: inteira


def test_regras_sem_abertura_nem_numero_de_campanha():
    a = [NS(tipo=t, texto=x) for t, x in (("mensagem_vencedora", "ola abertura"), ("trava", "HTTP 429"), ("regra_dono", "Nunca confirmar reunião"),
                                          ("falhou", "Pitch: 1,8% útil"), ("falhou", "Pular etapas"))]
    assert e.regras_curtas(a) == "- Nunca confirmar reunião\n- NÃO FUNCIONOU: Pular etapas"


@pytest.mark.parametrize("texto,conversa,ruim", [
    ("Bom dia! Confirmado aqui. Já vou avisar para liberar a liberação do serviço", "", True),
    ("Seu pagamento foi recebido, obrigada!", "", True),
    ("Sua reunião está confirmada!", "", True),
    ("Tenho disponibilidade amanhã às 10h ou na quinta às 14h. Prefere agendar?", "", True),
    ("Are you available tomorrow at 10 am for a call?", "", True),
    ("Custa a partir de R$ 9 mil.", "", True),
    ("Perfeito, Fulano. Confirmando então para amanhã, 30/12, às 15h10.", "CONTATO: 15:10 podemos", True),
    ("Perfeito, Fulano. Vou confirmar a reunião para amanhã, 30/12, às 15h10.", "CONTATO: 15:10 podemos", True),
    ("Qual o melhor período para a nossa reunião?", "", False),
    ("Segue o link para assinatura: https://secure.exemplo.com/abc", "NÓS: https://secure.exemplo.com/abc", True),
    ("Chave PIX para pagamento: fin@exemplo.com", "NÓS: chave pix fin@exemplo.com", True),
    ("Veja aqui: https://site.exemplo.com", "", True),
    ("O gateway é a partir de R$ 17 mil. Qual o melhor período para a reunião?", "", False),
    ("Amanhã às 10h anotado, já te mando as opções da reunião.", "CONTATO: pode ser amanhã às 10h?", False),
    ("Qual solução você procura: banco digital, gateway ou app?", "", False),
    ("Oi! Hoje você já usa algum gateway?", "", False)])
def test_travas_fixas(texto, conversa, ruim):
    assert bool(e.problema(texto, conversa, e.rotina_curta(ROTINA))) is ruim


@pytest.mark.parametrize("ultima,humano", [("Quero fazer o pagamento, o contrato já expirou", True), ("fiz o pix agora", True),
                                           ("oi, quanto custa o gateway de pagamento?", False), ("Tenho interesse", False),
                                           ("quero ver o contrato", True), ("I paid the invoice", True)])
def test_dinheiro_e_contrato_nao_sao_da_ia(ultima, humano):
    assert e.assunto_humano(ultima) is humano


def test_resposta_de_agenda_e_limpeza():
    for u in ("15:10 podemos", "Can we have the call at 3 pm, please? Is it ok for you"):
        assert e.problema(e.resposta_agenda(u), u, "") is None
        assert e.problema(e.resposta_neutra(u), u, "") is None
    assert e.limpar('"Prefere **banco digital** ou **app**?"') == "Prefere *banco digital* ou *app*?"
