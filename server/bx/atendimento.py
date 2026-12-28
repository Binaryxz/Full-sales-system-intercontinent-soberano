"""Reuniões só a partir de uma data: o atendimento segue normal, mas nenhuma reunião é proposta antes dela.

A data fica na configuração do executor de cada workspace (`reunioes_a_partir`, AAAA-MM-DD, horário de Brasília).
Ela entra no texto que orienta a IA a escrever respostas e na orquestradora das verticais. Um filtro também barra
o rascunho que cite uma data anterior (dd/mm, dd/mm/aaaa ou "dd de mês").
"""
from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx.db.models import IntegrationSetting, Workspace

TZ = ZoneInfo("America/Sao_Paulo")
MESES = {"janeiro": 1, "fevereiro": 2, "marco": 3, "março": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7, "agosto": 8,
         "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}
_NUM = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")
_EXT = re.compile(r"\b(\d{1,2})\s+de\s+(" + "|".join(MESES) + r")(?:\s+de\s+(\d{4}))?", re.I)


def a_partir(db: Db, ws: Workspace) -> date | None:
    row = db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id,
                                                     IntegrationSetting.integration == "executor"))
    d = (row.config or {}).get("reunioes_a_partir") if row else None
    try:
        return date.fromisoformat(str(d)) if d else None
    except ValueError:
        return None


def ativa(db: Db, ws: Workspace, hoje: date | None = None) -> date | None:
    d = a_partir(db, ws)
    return d if d and (hoje or datetime.now(TZ).date()) < d else None


def regra(db: Db, ws: Workspace, hoje: date | None = None) -> str:
    d = ativa(db, ws, hoje)
    if not d:
        return ""
    return (f"\nREGRA DE AGENDA: o atendimento é normal, mas reuniões só podem ser marcadas a partir de {d:%d/%m/%Y}. "
            f"Nunca proponha nem aceite reunião antes dessa data; se a pessoa pedir antes, explique com naturalidade que a "
            f"agenda abre em {d:%d/%m} e ofereça horários a partir daí.")


def _datas(texto: str, hoje: date):
    for dd, mm, aa in _NUM.findall(texto):
        yield int(dd), int(mm), int(aa) if aa else None
    for dd, mes, aa in _EXT.findall(texto):
        yield int(dd), MESES[mes.lower()], int(aa) if aa else None


def cita_data_antes(db: Db, ws: Workspace, texto: str, hoje: date | None = None) -> bool:
    hoje = hoje or datetime.now(TZ).date()
    limite = ativa(db, ws, hoje)
    if not limite:
        return False
    for dd, mm, aa in _datas(texto or "", hoje):
        ano = (aa + 2000 if aa and aa < 100 else aa) or (hoje.year if mm >= hoje.month else hoje.year + 1)
        try:
            d = date(ano, mm, dd)
        except ValueError:
            continue
        if hoje <= d < limite:
            return True
    return False


def aplicar_padrao(factory) -> list[str]:
    """No boot: põe a data padrão de reuniões nos workspaces que ainda não têm nenhuma. Não sobrescreve escolha humana."""
    from bx.executor import service as ex
    from bx.settings import get_settings
    d = get_settings().reunioes_a_partir_padrao
    if not d:
        return []
    feitos = []
    with factory()() as db:
        for ws in db.scalars(select(Workspace)):
            if "reunioes_a_partir" not in (ex.config(db, ws) or {}):
                ex.salvar_config(db, ws, reunioes_a_partir=d)
                from bx.auth.core import audit
                audit(db, "sistema:boot", "executor.config", workspace_id=ws.id, detail={"reunioes_a_partir": d, "origem": "padrao"})
                feitos.append(ws.slug)
        db.commit()
    return feitos
