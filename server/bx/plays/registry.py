"""Plays registrados na plataforma e o armazenamento deles no Postgres.

Fatia 1: só a rotina diária de LEITURA (R0/R1), que não tem efeito externo. Os plays com envio
(disparo Core, Play do Momentum, prospecção Europa) entram na fase 2, depois do outbox, e cada
passo com efeito passa pelo portão de política (`bx.policy.gate`).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session as Db

from bx.db.models import (CatalogItemRow, Conversation, Experiment, Front, IntegrationSetting, KillSwitchRow, Message,
                          PlayRunRow, PlayStepRow, Workspace)
from bx.plays.engine import PlayDefinition, PlayRun, Skip, Step, StepRecord


class SqlPlayStore:
    def __init__(self, db: Db, ws: Workspace):
        self.db, self.ws = db, ws

    def running(self, workspace, play, since):
        return self.db.scalar(select(PlayRunRow.id).where(PlayRunRow.workspace_id == self.ws.id, PlayRunRow.play == play,
                                                          PlayRunRow.status == "running", PlayRunRow.started_at > since)
                              .order_by(PlayRunRow.id.desc()).limit(1).with_for_update(skip_locked=True))

    def open(self, run: PlayRun) -> int:
        row = PlayRunRow(workspace_id=self.ws.id, play=run.play, trigger=run.trigger, status="running",
                         started_at=run.started_at, before=run.before)
        self.db.add(row)
        self.db.flush()
        return row.id

    def add_step(self, run_id: int, rec: StepRecord) -> None:
        self.db.add(PlayStepRow(run_id=run_id, position=rec.position, step=rec.step, status=rec.status,
                                result=rec.result[:4000], log=rec.log and rec.log[:20000], ms=rec.ms, effect=rec.effect))
        self.db.flush()

    def close(self, run_id: int, status, after) -> None:
        row = self.db.get(PlayRunRow, run_id)
        row.status, row.after, row.finished_at = status, after, datetime.now(timezone.utc)
        self.db.flush()

    def get(self, run_id: int) -> PlayRun | None:
        row = self.db.get(PlayRunRow, run_id)
        if row is None:
            return None
        self.db.refresh(row)
        return PlayRun(row.id, row.play, self.ws.slug, row.trigger, row.status, row.started_at, row.finished_at,
                       row.before, row.after,
                       [StepRecord(s.position, s.step, s.status, s.result, s.log, s.ms, s.effect) for s in row.steps])


def _snapshot(ctx) -> dict[str, float]:
    db, ws = ctx["db"], ctx["ws"]
    since = datetime.now(timezone.utc) - timedelta(days=1)
    c = lambda s: float(db.scalar(s) or 0)  # noqa: E731
    return {
        "mensagens_24h": c(select(func.count()).select_from(Message).where(Message.workspace_id == ws.id, Message.sent_at >= since)),
        "aguardando_resposta": c(select(func.count()).select_from(Conversation).where(
            Conversation.workspace_id == ws.id, Conversation.last_inbound_at.is_not(None),
            (Conversation.last_outbound_at.is_(None)) | (Conversation.last_outbound_at < Conversation.last_inbound_at))),
        "modelos_pendentes": c(select(func.count()).select_from(CatalogItemRow).where(
            CatalogItemRow.workspace_id == ws.id, CatalogItemRow.status == "pending_approval")),
    }


def _ingest(ctx, log):
    live = [i.integration for i in ctx["db"].scalars(select(IntegrationSetting).where(
        IntegrationSetting.workspace_id == ctx["ws"].id, IntegrationSetting.integration.in_(["chatwoot", "wati"]),
        IntegrationSetting.mode != "off"))]
    if not live:
        return Skip("Chatwoot e Wati em modo off (homologação ainda não configurada)")
    return Skip(f"leitura ao vivo de {', '.join(live)} entra com o adaptador de homologação (fase 1b)")


def _pending(ctx, log):
    db, ws = ctx["db"], ctx["ws"]
    since = datetime.now(timezone.utc) - timedelta(hours=48)
    rows = db.execute(select(Conversation.channel, func.count()).where(
        Conversation.workspace_id == ws.id, Conversation.last_inbound_at >= since,
        (Conversation.last_outbound_at.is_(None)) | (Conversation.last_outbound_at < Conversation.last_inbound_at))
        .group_by(Conversation.channel)).all()
    for ch, n in rows:
        log(f"{ch}: {n}")
    return f"{sum(n for _, n in rows)} conversas aguardando resposta nas últimas 48 h"


def _fronts(ctx, log):
    db, ws = ctx["db"], ctx["ws"]
    rows = db.scalars(select(Front).where(Front.workspace_id == ws.id)).all()
    active = [f for f in rows if f.state in ("principal", "exploratoria")]
    blocked = [f for f in active if f.authorized_daily_volume == 0]
    for f in blocked:
        done = sum(1 for v in f.readiness.values() if v)
        log(f"{f.product.code}/{f.market.code}: {done}/{len(f.readiness)} critérios de prontidão")
    return f"{len(active)} frentes ativas; {len(blocked)} sem volume autorizado (prontidão incompleta)"


def _kills(ctx, log):
    rows = ctx["db"].scalars(select(KillSwitchRow).where(KillSwitchRow.workspace_id == ctx["ws"].id,
                                                         KillSwitchRow.released_at.is_(None))).all()
    for k in rows:
        log(f"{k.scope}={k.value}: {k.reason}")
    return f"{len(rows)} kill switch(es) ativo(s)"


def _experiments(ctx, log):
    n = ctx["db"].scalar(select(func.count()).select_from(Experiment).where(
        Experiment.workspace_id == ctx["ws"].id, Experiment.status == "running")) or 0
    if not n:
        return Skip("nenhum experimento rodando nesta plataforma ainda (legado segue no sistema antigo)")
    return f"{n} experimento(s) em andamento: guardrails avaliados"


def _catalog(ctx, log):
    db, ws = ctx["db"], ctx["ws"]
    rows = db.execute(select(CatalogItemRow.kind, func.count()).where(
        CatalogItemRow.workspace_id == ws.id, CatalogItemRow.status == "pending_approval").group_by(CatalogItemRow.kind)).all()
    for k, n in rows:
        log(f"{k}: {n}")
    return f"{sum(n for _, n in rows)} modelos importados aguardando aprovação"


def _radar(ctx, log):
    """Resumo do radar nas últimas 24 h (a coleta em si é do agendador; aqui é só leitura)."""
    from bx.db.models import Competitor, CompetitorItem, CompetitorSnapshot, CompetitorSource
    db, ws = ctx["db"], ctx["ws"]
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    tracked = db.scalar(select(func.count()).select_from(Competitor).where(Competitor.workspace_id == ws.id,
                                                                           Competitor.status == "tracked")) or 0
    if not tracked:
        return Skip("nenhum concorrente monitorado")
    items = db.execute(select(CompetitorItem.kind, func.count()).where(
        CompetitorItem.workspace_id == ws.id, CompetitorItem.fetched_at >= since, CompetitorItem.kind != "ig_profile")
        .group_by(CompetitorItem.kind)).all()
    changes = db.scalar(select(func.count()).select_from(CompetitorSnapshot).where(
        CompetitorSnapshot.workspace_id == ws.id, CompetitorSnapshot.changed.is_(True), CompetitorSnapshot.fetched_at >= since)) or 0
    stale = db.scalar(select(func.count()).select_from(CompetitorSource).join(Competitor).where(
        CompetitorSource.workspace_id == ws.id, CompetitorSource.active.is_(True), Competitor.status == "tracked",
        (CompetitorSource.last_checked_at.is_(None)) | (CompetitorSource.last_checked_at < since))) or 0
    for k, n in items:
        log(f"{k}: {n} novos")
    if stale:
        log(f"{stale} fontes sem coleta há mais de 24 h (agendador ligado? BX_RADAR_SCHEDULER)")
    return f"{tracked} concorrentes; {changes} mudanças de site e {sum(n for _, n in items)} publicações em 24 h"


def _prospect(ctx, log):
    """Funil da prospecção BR (base aberta de CNPJ): só leitura."""
    from bx.prospect.service import resumo
    r = resumo(ctx["db"], ctx["ws"])
    if not r["total"]:
        return Skip("nenhum lead importado")
    for st, n in r["por_estagio"].items():
        log(f"{st}: {n}")
    return f"{r['total']} leads; {r['pendentes_enriquecimento']} na fila de enriquecimento; {r['suprimidos']} em supressão"


def _scanner(ctx, log):
    """Último scanner do Chatwoot: achados ruins e conversas esperando resposta (só leitura)."""
    from bx.db.models import ScanSnapshot
    db, ws = ctx["db"], ctx["ws"]
    s = db.scalar(select(ScanSnapshot).where(ScanSnapshot.workspace_id == ws.id).order_by(ScanSnapshot.generated_at.desc()).limit(1))
    if s is None:
        return Skip("sem varredura")
    ruins = [f for f in s.summary.get("findings", []) if f.get("nivel") == "ruim"]
    for f in ruins[:8]:
        log(f["texto"])
    idade = (datetime.now(timezone.utc) - s.generated_at).total_seconds() / 3600
    if idade > 48:
        log(f"varredura com {idade:.0f} h: rode de novo")
    return f"{len(ruins)} problemas na última varredura ({s.generated_at:%d/%m %H:%M})"


DAILY_READ = PlayDefinition("rotina_diaria", [
    Step("Ingestão Chatwoot/Wati", _ingest),
    Step("Pendências de resposta", _pending),
    Step("Prontidão das frentes", _fronts),
    Step("Kill switches", _kills),
    Step("Guardrails de experimentos", _experiments),
    Step("Modelos pendentes de aprovação", _catalog),
    Step("Radar de concorrentes", _radar),
    Step("Prospecção BR", _prospect),
    Step("Scanner do Chatwoot", _scanner),
], snapshot=_snapshot)

PLAYS = {DAILY_READ.name: DAILY_READ}
