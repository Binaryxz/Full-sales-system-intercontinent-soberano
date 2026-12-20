"""Regras de ligação. Portado de Omnichannel_integrated/src/omnichannel/policy.py.

Mudança: o consentimento não vem mais de etiqueta do Chatwoot, e sim do registro central
(`PolicyContext.has_consent`, finalidade `call`). Normalização E.164, limite de tentativas e
próxima janela de ligação ficam iguais ao original.
"""
from __future__ import annotations

import re
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


def normalize_phone(raw: str | None) -> str | None:
    """Só aceita número internacional (E.164)."""
    if not raw:
        return None
    digits = re.sub(r"[^\d+]", "", str(raw))
    if not digits.startswith("+"):
        return None
    digits = "+" + digits[1:].replace("+", "")
    return digits if 8 <= len(digits) - 1 <= 15 else None


def _days(spec: str) -> set[int]:
    out: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out.update(range(int(a), int(b) + 1))
        elif part:
            out.add(int(part))
    return out or set(range(1, 8))


def next_window(tz_name: str, business_hours: str, business_days: str, now: datetime | None = None) -> datetime:
    """Agora, se estiver no horário; senão, a próxima abertura (em UTC)."""
    tz = ZoneInfo(tz_name)
    local = (now or datetime.now(timezone.utc)).astimezone(tz)
    s, e = business_hours.split("-", 1)
    start, end = time.fromisoformat(s.strip()), time.fromisoformat(e.strip())
    days = _days(business_days)
    for offset in range(0, 8):
        day = (local + timedelta(days=offset)).date()
        if day.isoweekday() not in days:
            continue
        open_at, close_at = datetime.combine(day, start, tz), datetime.combine(day, end, tz)
        if offset == 0 and open_at <= local < close_at:
            return local.astimezone(timezone.utc)
        if local < open_at:
            return open_at.astimezone(timezone.utc)
    raise ValueError("horário de ligação inválido")


def attempts_left(attempts: int, max_attempts: int) -> bool:
    return attempts < max_attempts
