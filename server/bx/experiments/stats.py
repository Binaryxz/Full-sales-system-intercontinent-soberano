"""Estatística dos experimentos.

Portado de agent_monitor_core/ops/wati_ops.py (`z_teste`, `n_necessario`), com o mesmo resultado
numérico, e generalizado para alfa e poder configuráveis.
"""
from __future__ import annotations

from statistics import NormalDist

_N = NormalDist()


def z_two_proportions(x_control: int, n_control: int, x_arm: int, n_arm: int) -> float:
    """Estatística z de duas proporções (braço contra controle). 0 quando não há dado."""
    if not n_control or not n_arm:
        return 0.0
    p = (x_control + x_arm) / (n_control + n_arm)
    if p in (0, 1):
        return 0.0
    se = (p * (1 - p) * (1 / n_control + 1 / n_arm)) ** 0.5
    return ((x_arm / n_arm) - (x_control / n_control)) / se


def n_required(baseline: float, relative_effect: float = 1.0, alpha: float = 0.05, power: float = 0.8) -> int:
    """Unidades por braço para detectar `relative_effect` sobre `baseline` (teste bicaudal)."""
    if not 0 < baseline < 1:
        raise ValueError("baseline deve estar entre 0 e 1")
    p1, p2 = baseline, baseline * (1 + relative_effect)
    if not 0 < p2 < 1 or p1 == p2:
        raise ValueError("efeito leva a proporção para fora de (0, 1) ou é nulo")
    za, zb = _N.inv_cdf(1 - alpha / 2), _N.inv_cdf(power)
    pm = (p1 + p2) / 2
    num = (za * (2 * pm * (1 - pm)) ** 0.5 + zb * (p1 * (1 - p1) + p2 * (1 - p2)) ** 0.5) ** 2
    return int(num / (p2 - p1) ** 2) + 1


def z_critical(alpha: float = 0.05) -> float:
    return _N.inv_cdf(1 - alpha / 2)
