"""Guardrails e regra de decisão dos experimentos.

Origens:
  * Prospecção Europa `apply_guardrails`: pausa braço por opt-out, bloqueio e erro Meta 131049.
  * Core PLAYBOOK "Ciclo diário de experimentos": braço com reclamação >= 2% dos entregues morre
    na hora; nunca declarar vencedor antes do n; |z| >= 1,96 com n atingido = vencedor, que vira
    controle; empate fica com decisão humana (o mais honesto/barato).
  * Core `spam_recente`/`conta_travada`: trava em tempo real durante o disparo.

As funções são puras: recebem contagens e devolvem decisões. Quem chama grava o
`GuardrailEvent` e aplica a pausa.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from .stats import n_required, z_critical, z_two_proportions


@dataclass(frozen=True)
class GuardrailConfig:
    min_sends: int = 100                # Europa: mínimo para julgar taxas de pausa
    max_opt_out_rate: float = 0.03      # Europa
    max_block_rate: float = 0.01        # Europa
    max_131049_rate: float = 0.05       # Europa
    kill_complaint_rate: float = 0.02   # Core: morre na hora
    min_delivered_for_kill: int = 50
    stop_day_spam_rate: float = 0.20    # Core: trava em tempo real


@dataclass(frozen=True)
class ArmCounts:
    arm_id: str
    sent: int = 0
    delivered: int = 0
    opt_outs: int = 0
    complaints: int = 0
    blocks: int = 0
    failed_131049: int = 0
    successes: int = 0                  # métrica primária (ex.: reunião realizada)
    is_control: bool = False


@dataclass(frozen=True)
class ArmVerdict:
    arm_id: str
    action: Literal["keep", "pause", "kill"]
    reason: str = ""


def evaluate_arm(c: ArmCounts, cfg: GuardrailConfig = GuardrailConfig()) -> ArmVerdict:
    if c.delivered >= cfg.min_delivered_for_kill and c.complaints / c.delivered >= cfg.kill_complaint_rate:
        return ArmVerdict(c.arm_id, "kill", f"reclamação {c.complaints}/{c.delivered} >= {cfg.kill_complaint_rate:.0%}")
    attempts = c.sent + c.failed_131049
    if c.sent >= cfg.min_sends and c.opt_outs / c.sent > cfg.max_opt_out_rate:
        return ArmVerdict(c.arm_id, "pause", f"opt-out {c.opt_outs}/{c.sent}")
    if c.sent >= cfg.min_sends and c.blocks / c.sent > cfg.max_block_rate:
        return ArmVerdict(c.arm_id, "pause", f"bloqueios {c.blocks}/{c.sent}")
    if attempts >= cfg.min_sends and c.failed_131049 / attempts > cfg.max_131049_rate:
        return ArmVerdict(c.arm_id, "pause", f"Meta 131049 {c.failed_131049}/{attempts}")
    return ArmVerdict(c.arm_id, "keep")


@dataclass(frozen=True)
class ChannelHealth:
    ok: bool
    action: Literal["continue", "stop_day", "stop_all"]
    reason: str = ""


LOCK_MARKERS = ("locked", "restrict", "banned", "disabled")


def channel_health(recent_failure_details: list[str], cfg: GuardrailConfig = GuardrailConfig()) -> ChannelHealth:
    """Amostra dos envios recentes (texto do erro, '' quando entregue)."""
    if not recent_failure_details:
        return ChannelHealth(True, "continue")
    low = [d.lower() for d in recent_failure_details]
    locked = next((d for d in recent_failure_details if any(k in d.lower() for k in LOCK_MARKERS)), None)
    if locked:
        return ChannelHealth(False, "stop_all", f"conta restrita: {locked[:120]}")
    spam = sum(1 for d in low if "spam" in d) / len(low)
    if spam >= cfg.stop_day_spam_rate:
        return ChannelHealth(False, "stop_day", f"bloqueio por spam em {spam:.0%} dos envios recentes")
    return ChannelHealth(True, "continue")


@dataclass(frozen=True)
class ExperimentDecision:
    status: Literal["running", "winner", "tie_needs_human", "invalid"]
    winner: str | None = None
    n_target: int = 0
    z: dict[str, float] = field(default_factory=dict)
    reason: str = ""


def decide(arms: list[ArmCounts], n_target: int | None = None, baseline_floor: float = 0.004,
           relative_effect: float = 1.0, alpha: float = 0.05) -> ExperimentDecision:
    """Regra da Core. Só decide com n atingido em todos os braços vivos; antes disso, `running`.

    `n_target` deve vir do pré-registro do experimento. Sem ele (só para relatório), é estimado
    pela taxa atual do controle, como no legado; esse alvo móvel não serve para encerrar.
    """
    control = next((a for a in arms if a.is_control), None)
    if control is None:
        return ExperimentDecision("invalid", reason="experimento sem controle")
    if n_target is None:
        base = control.successes / control.delivered if control.delivered else baseline_floor
        n_target = n_required(max(base, baseline_floor), relative_effect, alpha)
    target = n_target
    zs = {a.arm_id: z_two_proportions(control.successes, control.delivered, a.successes, a.delivered)
          for a in arms if not a.is_control}
    if any(a.delivered < target for a in arms):
        return ExperimentDecision("running", n_target=target, z=zs, reason="n necessário ainda não atingido")
    crit = z_critical(alpha)
    ctrl_complaint = control.complaints / control.delivered if control.delivered else 0.0
    better = [a for a in arms if not a.is_control and zs[a.arm_id] >= crit
              and (a.complaints / a.delivered if a.delivered else 0.0) <= ctrl_complaint]
    if better:
        best = max(better, key=lambda a: zs[a.arm_id])
        return ExperimentDecision("winner", best.arm_id, target, zs, f"z={zs[best.arm_id]:+.2f} >= {crit:.2f}")
    return ExperimentDecision("tie_needs_human", None, target, zs, "sem diferença significativa com n atingido")
