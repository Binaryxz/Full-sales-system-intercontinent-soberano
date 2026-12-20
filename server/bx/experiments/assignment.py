"""Atribuição imutável de unidades experimentais (pessoa ou conta) a braços.

Corrige o segundo achado da auditoria: `dispatcher.py:461` da Prospecção Europa sorteava de novo
na hora do envio e reescrevia `sends.variant`. Aqui a atribuição é feita uma vez, persistida
antes de qualquer exposição e nunca trocada. Se o braço atribuído for pausado depois, o envio
dessa unidade é BLOQUEADO; ela não migra em silêncio para outro braço.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from .allocator import Allocation, Arm, NoEligibleArm, choose


@dataclass(frozen=True)
class Assignment:
    experiment_id: str
    unit_id: str
    arm_id: str
    method: str
    algorithm: str
    assigned_at: datetime


class AssignmentStore(Protocol):
    def get(self, experiment_id: str, unit_id: str) -> Assignment | None: ...

    def insert_if_absent(self, a: Assignment) -> Assignment:
        """Grava se não existir e devolve a atribuição vigente (a já gravada vence a corrida)."""
        ...


class MemoryAssignmentStore:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], Assignment] = {}

    def get(self, experiment_id: str, unit_id: str) -> Assignment | None:
        return self.rows.get((experiment_id, unit_id))

    def insert_if_absent(self, a: Assignment) -> Assignment:
        return self.rows.setdefault((a.experiment_id, a.unit_id), a)


@dataclass(frozen=True)
class SendDecision:
    allowed: bool
    arm_id: str | None
    reason: str
    assignment: Assignment | None = None


def assign(store: AssignmentStore, experiment_id: str, unit_id: str, arms: list[Arm],
           rng: random.Random, *, exploration: float = 0.2, min_control_share: float = 0.0,
           now: datetime | None = None) -> SendDecision:
    """Atribui (ou recupera) o braço da unidade e diz se ela pode receber o envio agora."""
    current = store.get(experiment_id, unit_id)
    if current is None:
        try:
            alloc: Allocation = choose(arms, rng, exploration, min_control_share)
        except NoEligibleArm as e:
            return SendDecision(False, None, f"no_eligible_arm: {e}")
        current = store.insert_if_absent(Assignment(
            experiment_id, unit_id, alloc.arm_id, alloc.method, alloc.algorithm,
            now or datetime.now(timezone.utc)))
    status = {a.arm_id: a.status for a in arms}.get(current.arm_id)
    if status != "active":
        return SendDecision(False, current.arm_id, f"assigned_arm_{status or 'missing'}", current)
    return SendDecision(True, current.arm_id, "ok", current)
