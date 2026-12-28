from datetime import datetime, timezone

from bx.executor.atuacoes import ATUACOES, POR_ID, TIPOS
from bx.executor.binaryplat import mascarar
from bx.executor.service import PROIBIDO, _norm, devido, validar

SEG_0930_SP = datetime(2026, 12, 28, 12, 30, tzinfo=timezone.utc)  # segunda 09:30 em São Paulo


def test_agenda_horario_intervalo_e_fim_de_semana():
    assert devido({"dias": "1-5", "horarios": ["09:30"]}, SEG_0930_SP, "America/Sao_Paulo") == "2026-12-28T09:30"
    assert devido({"dias": "1-5", "horarios": ["09:00"]}, SEG_0930_SP, "America/Sao_Paulo") is None  # passou da tolerância
    assert devido({"dias": "1-5", "intervalo_min": 60, "janela": "09:10-18:00"}, SEG_0930_SP, "America/Sao_Paulo") == "2026-12-28T09:10"
    assert devido({"dias": "1-5", "intervalo_min": 60, "janela": "09:00-18:00"}, SEG_0930_SP, "America/Sao_Paulo") is None
    assert devido({"dias": "1-5", "intervalo_min": 60, "janela": "10:13-19:13"}, SEG_0930_SP, "America/Sao_Paulo") is None
    domingo = datetime(2026, 12, 27, 12, 30, tzinfo=timezone.utc)
    assert devido({"dias": "1-5", "horarios": ["09:30"]}, domingo, "America/Sao_Paulo") is None
    assert devido({"dias": "1-7", "horarios": ["09:30"]}, domingo, "America/Sao_Paulo") == "2026-12-27T09:30"


def test_catalogo_consistente_e_planos_seed_validos():
    assert {a["workspace"] for a in ATUACOES} == {"binary", "core"}
    for a in ATUACOES:
        assert validar(a["id"], a["tarefas"]) == [], a["id"]
        assert all(c["nome"] and c["onde"] in ("plataforma", "legado") for c in a["credenciais"])
        assert all(t["tipo"] in TIPOS for t in a["tarefas"])
    assert all(t["executor"] == "opus" for a in ATUACOES for t in a["tarefas"] if t["tipo"] == "video_opus")


def test_validador_recusa_teto_tipo_e_executor():
    base = [dict(t) for t in POR_ID["core_outbound"]["tarefas"]]
    base[3] = {**base[3], "quantidade": 5000}
    assert any("teto" in e for e in validar("core_outbound", base))
    assert any("tipo desconhecido" in e for e in validar("core_outbound", [{"id": "x1", "tipo": "disparar_em_massa", "agenda": {"dias": "1-5", "horarios": ["10:00"]}}]))
    assert any("vídeo" in e for e in validar("core_conteudo", [{"id": "v", "tipo": "video_opus", "executor": "binary_plat", "quantidade": 1,
                                                                 "agenda": {"dias": "1-5", "horarios": ["08:00"]}}]))
    assert validar("nao_existe", []) == ["atuação desconhecida: nao_existe"]


def test_texto_proibido_e_mascara():
    assert PROIBIDO.search(_norm("Olá! Vimos seu interesse em abrir uma conta"))
    assert PROIBIDO.search(_norm("Recebemos sua solicitação"))
    assert not PROIBIDO.search(_norm("Confirmação de contato: este número está cadastrado na Receita?"))
    m = mascarar("me liga no +55 11 98765-4321 ou joao@empresa.com")
    assert "98765" not in m and "joao@" not in m and "<telefone>" in m and "<email>" in m
