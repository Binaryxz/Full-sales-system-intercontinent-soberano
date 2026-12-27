"""Validação de formato de telefone brasileiro (etapa 2.6): libphonenumber, offline, sem limite.

Confirma só o formato. Corrige celular pré-2012 sem o 9 e marca placeholder (dígitos repetidos) como suspeito.
"""
from __future__ import annotations

import phonenumbers

TIPOS = {phonenumbers.PhoneNumberType.MOBILE: "celular", phonenumbers.PhoneNumberType.FIXED_LINE: "fixo",
         phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE: "fixo_ou_celular", phonenumbers.PhoneNumberType.VOIP: "voip"}


def _parse(c: str):
    try:
        p = phonenumbers.parse(c, "BR")
    except phonenumbers.NumberParseException:
        return None
    return p if phonenumbers.is_valid_number(p) else None


def validar(bruto: str | None) -> dict:
    d = "".join(ch for ch in (bruto or "") if ch.isdigit())
    if not d:
        return {"status": "sem_numero", "tipo": None, "e164": None, "nove_adicionado": False}
    if d.startswith("55") and len(d) > 11:
        d = d[2:]
    d = d.lstrip("0") if len(d) > 11 else d
    p, nove = _parse("+55" + d), False
    if p is None and len(d) == 10 and d[2] in "6789":
        p, nove = _parse("+55" + d[:2] + "9" + d[2:]), True
    if p is None:
        return {"status": "invalido", "tipo": None, "e164": None, "nove_adicionado": False}
    local = ("9" + d[2:]) if nove else d[2:]
    return {"status": "suspeito_repetido" if len(set(local)) == 1 else "valido",
            "tipo": TIPOS.get(phonenumbers.number_type(p), "outro"),
            "e164": phonenumbers.format_number(p, phonenumbers.PhoneNumberFormat.E164), "nove_adicionado": nove}
