"""Importador do histórico (sem banco): WhatsApp .txt, planilhas, JSON do Chatwoot, zip, análise e chave de versão."""
import io
import json
import zipfile

from bx.verticais import importador as imp

WA = """28/11/2026 09:31 - Binary XZ: Olá João, aqui é a Aline da Binary XZ. Posso te mostrar o Fintech OS em 15 min?
28/11/2026 09:40 - João Silva: Oi, pode sim. Quanto custa?
continua a mensagem do João
28/11/2026 09:41 - Binary XZ: A partir de R$ 30 mil. Reunião marcada para amanhã 10h: meet.google.com/abc-defg
28/11/2026 09:42 - João Silva: <Mídia oculta>
"""

WA_IOS = """[01/12/2026, 14:05:11] Binary XZ: Olá Maria, aqui é a Aline da Binary XZ. Posso te mostrar o Fintech OS em 15 min?
[03/12/2026, 10:00:00] Binary XZ: Maria, consegue ver isso esta semana?
[03/12/2026, 10:30:00] Maria: Por favor me remova da lista, não tenho interesse. Meu fone +55 11 98888-7777
"""


def test_whatsapp_android_e_analise():
    c = imp.whatsapp_txt("Conversa do WhatsApp com João Silva.txt", WA, set())
    assert c and c.contato == "João Silva" and [m.de for m in c.msgs] == ["nos", "contato", "nos"]
    assert "continua a mensagem" in c.msgs[1].texto
    a = imp.analisar(c)
    assert a.iniciada_por == "nos" and a.respondeu and a.positivo and a.converteu and not a.optout and a.dia == "2026-11-28"
    assert a.abertura.startswith("Olá João") and a.followup is None


def test_whatsapp_ios_followup_optout_e_mascara():
    lote = imp.ler("WhatsApp Chat - Maria.zip", _zip({"_chat.txt": WA_IOS}), {"Binary XZ"})
    assert len(lote.conversas) == 1 and lote.conversas[0].contato == "Maria"
    a = imp.analisar(lote.conversas[0])
    assert a.followup.startswith("Maria, consegue") and a.optout and not a.positivo and not a.converteu
    msgs = imp.mascarar_msgs(lote.conversas[0])
    assert "98888" not in json.dumps(msgs)


def test_mesma_abertura_com_nomes_diferentes_e_a_mesma_versao():
    a = imp.chave_versao("Olá João, aqui é a Aline da Binary XZ. Posso te mostrar o Fintech OS em 15 min?", "João Silva")
    b = imp.chave_versao("Olá Maria, aqui é a Aline da Binary XZ. Posso te mostrar o Fintech OS em 20 min?", "Maria")
    c = imp.chave_versao("Oi! Vi que sua empresa abriu agora. Quer conhecer?", "Maria")
    assert a == b != c


def test_planilha_de_mensagens_e_de_totais():
    csv_msgs = ("data;conversa;direcao;texto\n01/12/2026 10:00;a1;enviada;Olá, conhece o Agro OS?\n"
                "01/12/2026 11:00;a1;recebida;Sim, quero agendar\n02/12/2026 10:00;a2;enviada;Olá, conhece o Agro OS?\n").encode()
    lote = imp.ler("historico.csv", csv_msgs)
    assert len(lote.conversas) == 2
    assert imp.analisar(next(c for c in lote.conversas if len(c.msgs) == 2)).positivo
    csv_tot = "Data,Disparos,Respostas,Reuniões\n2026-12-01,400,35,3\n2026-12-02,380,20,1\n".encode()
    lote = imp.ler("placar.csv", csv_tot)
    assert lote.totais["2026-12-01"] == {"disparos": 400, "respostas": 35, "reunioes": 3}


def test_xlsx_e_json_do_chatwoot_e_arquivo_ruim():
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.append(["dia", "enviadas", "conversoes"])
    wb.active.append(["2026-12-05", 100, 2])
    buf = io.BytesIO()
    wb.save(buf)
    assert imp.ler("p.xlsx", buf.getvalue()).totais["2026-12-05"] == {"disparos": 100, "conversoes": 2}
    cw = [{"id": 7, "account_id": 2, "meta": {"sender": {"name": "Ana"}}, "messages": [
        {"message_type": 1, "content": "Olá Ana, posso te ligar?", "created_at": 1764583200},
        {"message_type": 2, "content": "evento", "created_at": 1764583201},
        {"message_type": 0, "content": "pode sim", "created_at": 1764583300}]}]
    lote = imp.ler("chatwoot.json", json.dumps(cw).encode())
    assert len(lote.conversas) == 1 and [m.de for m in lote.conversas[0].msgs] == ["nos", "contato"]
    ruim = imp.ler("x.pdf", b"%PDF")
    assert not ruim.conversas and ruim.avisos


def _zip(arquivos: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, t in arquivos.items():
            z.writestr(n, t)
    return buf.getvalue()
