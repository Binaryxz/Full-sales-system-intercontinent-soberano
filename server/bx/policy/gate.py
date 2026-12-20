"""Portão de política: decide se uma ação externa pode acontecer agora, e em que modo.

Pipeline obrigatório (prompt mestre): evento → persistência → deduplicação → POLÍTICA →
consentimento/supressão → aprovação → fila → envio idempotente → ...

Ordem das verificações (a primeira que bloqueia vence; nada aqui é decidido por modelo):
  1. R4 proibido (persona falsa, evasão de plataforma, ação sem tipo conhecido)
  2. supressão (opt-out, não-ligar) — vale para qualquer campanha e produto do workspace
  3. takeover humano ativo na conversa
  4. consentimento exigido pela política do canal/mercado
  5. kill switch (workspace, produto, mercado, canal, agente, integração; por tipo de ação)
  6. modo da integração (off, dry-run, allowlist, shadow, canary, on)
  7. janela de envio (fim de semana, horário local do destinatário, janela de 24 h)
  8. aprovação humana para R3
Qualquer exceção na avaliação vira bloqueio (fail closed).

Origens: Core `pausado()` (PAUSA bloqueia disparo e follow-up, não resposta; fim de semana),
Omnichannel `policy.check` (não-ligar, consentimento, allowlist de teste), Europa `can_message`
(consentimento com validade) e Core responder (takeover humano).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time
from enum import IntEnum
from typing import Callable, Literal
from zoneinfo import ZoneInfo

Mode = Literal["off", "dry_run", "allowlist", "shadow", "canary", "on"]
ActionKind = Literal["first_touch", "followup", "reply", "call", "public_post", "dm", "proposal", "crm_write"]
Channel = Literal["whatsapp", "email", "instagram", "linkedin", "voice", "reddit", "discord", "crm"]
Outcome = Literal["execute", "simulate", "needs_approval", "block"]


class Risk(IntEnum):
    R0 = 0  # leitura
    R1 = 1  # preparação
    R2 = 2  # execução condicionada
    R3 = 3  # alto risco: aprovação humana
    R4 = 4  # proibido


# Risco padrão por tipo de ação (a política do mercado pode subir, nunca descer).
DEFAULT_RISK: dict[str, Risk] = {
    "reply": Risk.R2, "followup": Risk.R2, "crm_write": Risk.R2,
    "first_touch": Risk.R3, "call": Risk.R3, "public_post": Risk.R3, "dm": Risk.R3, "proposal": Risk.R3,
}
# Ações que a PAUSA (kill switch de disparo) interrompe; resposta a quem escreveu continua (Core 12/11).
OUTBOUND_KINDS = frozenset({"first_touch", "followup", "call", "public_post", "dm"})


@dataclass(frozen=True)
class Action:
    workspace: str
    kind: str
    channel: str
    recipient_key: str               # telefone E.164, e-mail ou username normalizado
    purpose: str = "marketing"
    product: str | None = None
    market: str | None = None        # ISO-3166 alfa-2 em minúsculas: br, gb, de, ie
    agent: str | None = None
    integration: str | None = None
    recipient_tz: str | None = None
    approved_by: str | None = None
    forbidden_reason: str | None = None   # preenchido por detectores (persona falsa, evasão)
    service_window_open: bool | None = None


@dataclass(frozen=True)
class KillSwitch:
    scope: Literal["workspace", "product", "market", "channel", "agent", "integration"]
    value: str
    kinds: frozenset[str] = OUTBOUND_KINDS
    reason: str = ""


@dataclass(frozen=True)
class SendWindow:
    tz: str
    start: time = time(9, 30)
    end: time = time(17, 30)
    weekdays: frozenset[int] = frozenset({1, 2, 3, 4, 5})   # isoweekday; Core: sem fim de semana


@dataclass
class PolicyContext:
    """O que o portão precisa saber. Na API vem do Postgres; nos testes, montado à mão."""
    is_suppressed: Callable[[str, str, str], bool]                 # (workspace, channel, key)
    has_consent: Callable[[str, str, str, str], bool]              # (workspace, channel, key, purpose)
    human_takeover: Callable[[str, str], bool]                     # (workspace, key)
    mode_for: Callable[[str, str | None], Mode]                    # (workspace, integration)
    allowlist: Callable[[str], frozenset[str]]                     # workspace -> chaves liberadas
    kill_switches: list[KillSwitch] = field(default_factory=list)
    consent_required: Callable[[Action], bool] = lambda a: a.kind in OUTBOUND_KINDS
    window_for: Callable[[Action], SendWindow | None] = lambda a: None
    risk_for: Callable[[Action], Risk] = lambda a: DEFAULT_RISK.get(a.kind, Risk.R4)


@dataclass(frozen=True)
class Verdict:
    outcome: Outcome
    reason: str
    risk: Risk
    mode: Mode | None = None
    checks: tuple[str, ...] = ()

    @property
    def allowed(self) -> bool:
        return self.outcome == "execute"


def _kill_hit(a: Action, k: KillSwitch) -> bool:
    val = {"workspace": a.workspace, "product": a.product, "market": a.market, "channel": a.channel,
           "agent": a.agent, "integration": a.integration}[k.scope]
    return val == k.value and a.kind in k.kinds


def in_window(w: SendWindow, now: datetime) -> bool:
    local = now.astimezone(ZoneInfo(w.tz))
    return local.isoweekday() in w.weekdays and w.start <= local.time() < w.end


def evaluate(a: Action, ctx: PolicyContext, now: datetime) -> Verdict:
    checks: list[str] = []
    try:
        risk = ctx.risk_for(a)
        if a.forbidden_reason or risk is Risk.R4:
            return Verdict("block", f"R4: {a.forbidden_reason or 'ação não permitida'}", Risk.R4)
        checks.append("risk")
        if ctx.is_suppressed(a.workspace, a.channel, a.recipient_key):
            return Verdict("block", "destinatário suprimido (opt-out/não-ligar)", risk, checks=tuple(checks))
        checks.append("suppression")
        if ctx.human_takeover(a.workspace, a.recipient_key):
            return Verdict("block", "humano assumiu a conversa", risk, checks=tuple(checks))
        checks.append("takeover")
        if ctx.consent_required(a) and not ctx.has_consent(a.workspace, a.channel, a.recipient_key, a.purpose):
            return Verdict("block", f"sem consentimento para {a.channel}/{a.purpose}", risk, checks=tuple(checks))
        checks.append("consent")
        hit = next((k for k in ctx.kill_switches if _kill_hit(a, k)), None)
        if hit:
            return Verdict("block", f"kill switch {hit.scope}={hit.value}: {hit.reason}", risk, checks=tuple(checks))
        checks.append("kill_switch")
        mode = ctx.mode_for(a.workspace, a.integration)
        if mode == "off":
            return Verdict("block", "integração desligada (off)", risk, mode, tuple(checks))
        if mode == "allowlist" and a.recipient_key not in ctx.allowlist(a.workspace):
            return Verdict("block", "fora da allowlist de teste", risk, mode, tuple(checks))
        checks.append("mode")
        if a.kind == "reply" and a.channel == "whatsapp" and a.service_window_open is False:
            return Verdict("block", "janela de 24 h fechada: só template aprovado", risk, mode, tuple(checks))
        w = ctx.window_for(a)
        if w is not None and a.kind in OUTBOUND_KINDS and not in_window(w, now):
            return Verdict("block", "fora da janela de envio do destinatário", risk, mode, tuple(checks))
        checks.append("window")
        if risk >= Risk.R3 and not a.approved_by:
            return Verdict("needs_approval", "R3 exige aprovação humana", risk, mode, tuple(checks))
        checks.append("approval")
        if mode in ("dry_run", "shadow"):
            return Verdict("simulate", f"modo {mode}: registra sem efeito externo", risk, mode, tuple(checks))
        return Verdict("execute", "liberado", risk, mode, tuple(checks))
    except Exception as e:  # fail closed
        return Verdict("block", f"erro ao avaliar política ({type(e).__name__}): bloqueado", Risk.R4,
                       checks=tuple(checks))
