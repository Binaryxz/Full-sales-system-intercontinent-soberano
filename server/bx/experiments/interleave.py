"""Disparo intercalado e estratificado — o modelo de disparos da Core.

Origem: agent_monitor_core/ops/wati_ops.py `cmd_disparar`.

  * Estratificação: dentro de cada público (`stratum`), os braços se alternam em ciclo, com peso
    (o vencedor pode receber mais volume) — os públicos ficam balanceados entre braços.
  * Lotes intercalados A, B, C, A, B, C...: se a plataforma frear o número no meio do dia, todos
    os braços são atingidos igualmente e o experimento continua válido. (Lição do E1 da Core em
    10/11: braços enviados em sequência deixaram B e C sozinhos no bloqueio por spam.)

Diferença deliberada: só entram braços ativos, e a atribuição vai para o `AssignmentStore`
antes do envio; quem já tem braço mantém o seu.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Hashable, Iterable, Iterator

from .allocator import Arm, NoEligibleArm, eligible
from .assignment import Assignment, AssignmentStore


@dataclass(frozen=True)
class Unit:
    unit_id: str
    stratum: Hashable = "-"


def stratified_cycle(units: Iterable[Unit], arms: list[Arm], experiment_id: str, store: AssignmentStore,
                     now) -> list[tuple[Unit, str]]:
    """Atribui por ciclo ponderado dentro de cada estrato. Unidades já atribuídas mantêm o braço."""
    live = eligible(arms)
    if not live:
        raise NoEligibleArm("nenhum braço ativo para o disparo")
    active_ids = {a.arm_id for a in live}
    cycle = [a.arm_id for a in live for _ in range(max(1, a.weight))]
    counters: dict[Hashable, int] = defaultdict(int)
    out: list[tuple[Unit, str]] = []
    for u in units:
        prev = store.get(experiment_id, u.unit_id)
        if prev is not None:
            if prev.arm_id in active_ids:
                out.append((u, prev.arm_id))
            continue  # braço antigo pausado: não envia, não troca
        arm_id = cycle[counters[u.stratum] % len(cycle)]
        counters[u.stratum] += 1
        a = store.insert_if_absent(Assignment(experiment_id, u.unit_id, arm_id, "stratified_cycle",
                                              "core-interleave/2026-12-20", now))
        if a.arm_id in active_ids:
            out.append((u, a.arm_id))
    return out


def interleaved_batches(assigned: list[tuple[Unit, str]], arm_order: list[str],
                        batch_size: int = 10) -> Iterator[tuple[str, list[Unit]]]:
    """Gera lotes (braço, unidades) na ordem A, B, C, A, B, C..."""
    by_arm: dict[str, list[Unit]] = {a: [] for a in arm_order}
    for u, arm in assigned:
        by_arm.setdefault(arm, []).append(u)
    rounds = max(((len(v) + batch_size - 1) // batch_size for v in by_arm.values()), default=0)
    for i in range(rounds):
        for arm in by_arm:
            lot = by_arm[arm][i * batch_size:(i + 1) * batch_size]
            if lot:
                yield arm, lot
