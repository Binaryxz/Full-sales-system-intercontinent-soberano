"""Alocação de tráfego entre braços de um experimento.

Origem: Agentic_Prospeccao_europa/src/prospeccao/experiments.py (`Allocator`).

Correção do bug bloqueador da auditoria: o original fazia `return live or variants[:1]`, ou seja,
com TODOS os braços pausados a primeira variante voltava a ser elegível e era enviada. Aqui,
zero braços elegíveis levanta `NoEligibleArm`; quem chama pausa o experimento e não envia nada.

Outras garantias:
  * só braços com status `active` participam (pausado, morto ou encerrado nunca);
  * o controle mantém uma fatia mínima (`min_control_share`) enquanto o experimento roda,
    para o Thompson sampling não eliminá-lo sem decisão explícita;
  * a escolha devolve o método e o sorteio usados, para auditoria e reprodutibilidade.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Literal

ArmStatus = Literal["active", "paused", "killed", "closed"]
ALGORITHM_VERSION = "thompson-beta/2026-12-20"


class NoEligibleArm(Exception):
    """Nenhum braço pode receber tráfego: o experimento deve ser pausado e nada enviado."""


@dataclass(frozen=True)
class Arm:
    arm_id: str
    status: ArmStatus = "active"
    is_control: bool = False
    weight: int = 1
    prior: tuple[float, float] = (1.0, 1.0)
    trials: int = 0
    reward: float = 0.0

    def posterior(self) -> tuple[float, float]:
        a0, b0 = self.prior
        r = min(max(self.reward, 0.0), float(self.trials))
        return a0 + r, b0 + max(0.0, self.trials - r)


@dataclass(frozen=True)
class Allocation:
    arm_id: str
    method: Literal["single", "control_floor", "explore", "thompson"]
    draws: dict[str, float] = field(default_factory=dict)
    algorithm: str = ALGORITHM_VERSION


def eligible(arms: list[Arm]) -> list[Arm]:
    return [a for a in arms if a.status == "active"]


def choose(arms: list[Arm], rng: random.Random, exploration: float = 0.2,
           min_control_share: float = 0.0) -> Allocation:
    live = eligible(arms)
    if not live:
        raise NoEligibleArm("todos os braços estão pausados, mortos ou encerrados")
    if len(live) == 1:
        return Allocation(live[0].arm_id, "single")
    control = next((a for a in live if a.is_control), None)
    if control is not None and min_control_share > 0 and rng.random() < min_control_share:
        return Allocation(control.arm_id, "control_floor")
    if rng.random() < exploration:
        return Allocation(rng.choice(live).arm_id, "explore")
    draws = {a.arm_id: rng.betavariate(*a.posterior()) for a in live}
    return Allocation(max(draws, key=draws.__getitem__), "thompson", draws)


def prob_best(arms: list[Arm], rng: random.Random, samples: int = 4000) -> dict[str, float]:
    """P(cada braço ser o melhor) pelo posterior. Usado em relatório, nunca sozinho para decidir."""
    if not arms:
        return {}
    params = {a.arm_id: a.posterior() for a in arms}
    wins = dict.fromkeys(params, 0)
    for _ in range(samples):
        draws = {k: rng.betavariate(*p) for k, p in params.items()}
        wins[max(draws, key=draws.__getitem__)] += 1
    return {k: v / samples for k, v in wins.items()}
