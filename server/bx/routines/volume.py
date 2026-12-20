"""Rotinas de volume: meta diária, rampa do número e cadência.

Origens:
  * Momentum `getRoutine` (src/pipeline/sdr.ts): quantas primeiras abordagens por dia a meta de
    reuniões exige, com taxas reais dos últimos 30 dias quando há histórico (>= 20 contatos e
    alguma resposta) e estimativas da configuração quando não há.
  * Core PLAYBOOK: rampa do número novo 100 → 250 → 500 → 700, só com saúde verde (falha < 5%,
    sem 131048/131049, qualidade GREEN); reclamação/opt-out > 1% segura a rampa, > 2% corta pela
    metade; qualidade fora do verde para tudo. Teto = tier da Meta.
  * Prospecção Europa `dispatch`: teto efetivo = min(meta, tier × 0,8).
  * Core e Europa: cadência de follow-up por dias, parando em resposta/opt-out.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal


@dataclass(frozen=True)
class DailyTarget:
    goal_meetings_per_day: float
    reply_rate: float
    meeting_rate: float
    basis: Literal["historico", "estimativa"]
    needed_first_touches: int
    available_today: int
    warnings: list[str] = field(default_factory=list)


def daily_target(goal_meetings_per_day: float, contacts_30d: int, replies_30d: int, meetings_30d: int,
                 queued_first: int, contacted_today: int, daily_limit: int,
                 expected_reply_rate: float, expected_meeting_rate: float) -> DailyTarget:
    use_history = contacts_30d >= 20 and replies_30d > 0
    reply = replies_30d / contacts_30d if use_history else expected_reply_rate
    meeting = max(meetings_30d / replies_30d, 0.05) if use_history else expected_meeting_rate
    needed = math.ceil(goal_meetings_per_day / (reply * meeting))
    available = queued_first + contacted_today
    warnings = []
    if available < needed:
        warnings.append(f"A meta pede cerca de {needed} primeiras abordagens por dia e hoje há {available}.")
    if daily_limit < needed:
        warnings.append(f"O limite diário de abordagens ({daily_limit}) está abaixo do que a meta exige ({needed}).")
    return DailyTarget(goal_meetings_per_day, reply, meeting, "historico" if use_history else "estimativa",
                       needed, available, warnings)


Quality = Literal["GREEN", "YELLOW", "RED", "UNKNOWN"]
RAMP_STEPS = (100, 250, 500, 700)


@dataclass(frozen=True)
class ChannelDay:
    sent: int
    failed: int
    delivered: int
    complaints_or_optouts: int
    quality_errors: int          # 131048 / 131049 / limite
    quality: Quality


@dataclass(frozen=True)
class RampDecision:
    cap: int
    action: Literal["up", "hold", "halve", "stop"]
    reason: str


def next_cap(current_cap: int, last_day: ChannelDay | None, tier_limit: int, tier_safety: float = 0.8,
             steps: tuple[int, ...] = RAMP_STEPS) -> RampDecision:
    ceiling = int(tier_limit * tier_safety)
    if last_day is None:
        return RampDecision(min(steps[0], ceiling), "hold", "sem histórico: primeiro degrau")
    if last_day.quality not in ("GREEN",):
        return RampDecision(0, "stop", f"qualidade {last_day.quality}: parar e avisar")
    if last_day.quality_errors:
        return RampDecision(0, "stop", f"{last_day.quality_errors} erro(s) de qualidade/limite da Meta")
    complaint = last_day.complaints_or_optouts / last_day.delivered if last_day.delivered else 0.0
    if complaint > 0.02:
        return RampDecision(min(max(current_cap // 2, 1), ceiling), "halve", f"reclamação/opt-out {complaint:.1%} > 2%")
    fail = last_day.failed / last_day.sent if last_day.sent else 0.0
    if complaint > 0.01 or fail >= 0.05:
        return RampDecision(min(current_cap, ceiling), "hold", f"reclamação {complaint:.1%}, falha {fail:.1%}")
    higher = [s for s in steps if s > current_cap]
    target = higher[0] if higher else current_cap
    return RampDecision(min(target, ceiling), "up" if min(target, ceiling) > current_cap else "hold",
                        "saúde verde" + ("" if target <= ceiling else f"; limitado pelo tier ({ceiling})"))


@dataclass(frozen=True)
class CadenceStep:
    after_days: int
    template_keys: tuple[str, ...]
    closes: bool = False


# Core (Chatwoot, desde 07/12): D0 verificação → D+3 opt-in de preferência → D+10 encerra.
CORE_CADENCE = (
    CadenceStep(0, ("util_verif_v01_contato",)),
    CadenceStep(3, ("util_optin_v03_preferencia",)),
    CadenceStep(10, (), closes=True),
)


@dataclass(frozen=True)
class CadenceState:
    step_index: int          # último passo enviado
    sent_on: date
    replied: bool = False
    opted_out: bool = False
    human_owner: bool = False


def due_step(state: CadenceState, today: date, cadence: tuple[CadenceStep, ...]) -> tuple[int, CadenceStep] | None:
    """Próximo passo vencido, ou None. Resposta, opt-out ou dono humano encerram a cadência."""
    if state.replied or state.opted_out or state.human_owner:
        return None
    nxt = state.step_index + 1
    if nxt >= len(cadence):
        return None
    step = cadence[nxt]
    base_day = cadence[0].after_days
    origin = state.sent_on - timedelta(days=cadence[state.step_index].after_days - base_day)
    return (nxt, step) if today >= origin + timedelta(days=step.after_days) else None
