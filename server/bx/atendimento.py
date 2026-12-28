"""Data de início do atendimento: antes dela, nenhum modo passa de dry-run (nada é enviado nem executado de verdade).

A data fica na configuração do executor de cada workspace (`atendimento_inicio`, AAAA-MM-DD, horário de Brasília).
Vale para o executor, as verticais e o Polímata. Falha fechado: data ilegível conta como "ainda não começou".
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx.db.models import IntegrationSetting, Workspace

TZ = ZoneInfo("America/Sao_Paulo")
LIBERADOS = ("off", "dry_run", "shadow")


def inicio(db: Db, ws: Workspace) -> str | None:
    row = db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id,
                                                     IntegrationSetting.integration == "executor"))
    return (row.config or {}).get("atendimento_inicio") if row else None


def antes_do_inicio(db: Db, ws: Workspace, hoje: date | None = None) -> bool:
    d = inicio(db, ws)
    if not d:
        return False
    try:
        alvo = date.fromisoformat(str(d))
    except ValueError:
        return True
    return (hoje or datetime.now(TZ).date()) < alvo


def limitar(db: Db, ws: Workspace, mode: str, hoje: date | None = None) -> str:
    if mode in LIBERADOS or not antes_do_inicio(db, ws, hoje):
        return mode
    return "dry_run"
