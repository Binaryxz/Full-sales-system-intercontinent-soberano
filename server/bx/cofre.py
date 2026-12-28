"""Cofre de segredos do servidor: um arquivo no disco persistente do app (modo 600), fora do Git, do banco, do log
e das variáveis de ambiente (que no Flux são públicas).

Só o superadmin grava, pela tela de Integrações. Os valores nunca voltam pela API: ela só diz se cada um está definido.
Variável de ambiente, quando existe, tem precedência (útil em desenvolvimento e nos testes).
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

NOMES = {
    "binary_plat_key": "Binary plat · chave da API (abliterated)",
    "binary_plat_url": "Binary plat · URL da API",
    "polimata_url": "Polímata · URL do MCP",
    "polimata_token": "Polímata · token",
    "chatwoot_token": "Chatwoot · token de acesso (leitura das conversas)",
    "meta_token": "Meta · token da Graph API (WhatsApp)",
    "anthropic_key": "Anthropic · chave da API (IA Geral com Opus 5.5)",
}
SEGREDOS = {"binary_plat_key", "polimata_token", "chatwoot_token", "meta_token", "anthropic_key"}
_lock = threading.Lock()


def caminho() -> Path:
    if os.environ.get("BX_COFRE"):
        return Path(os.environ["BX_COFRE"])
    if Path("/app").is_dir() and os.access("/app", os.W_OK):
        return Path("/app/bxdata/cofre.json")
    return Path(os.environ.get("BX_APP_ROOT", ".")) / ".cofre.json"


def _ler() -> dict:
    p = caminho()
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except (OSError, ValueError):
        return {}


def get(nome: str) -> str | None:
    v = os.environ.get("BX_" + nome.upper()) or _ler().get(nome)
    return v or None


def definir(nome: str, valor: str | None) -> None:
    if nome not in NOMES:
        raise KeyError(nome)
    with _lock:
        d = _ler()
        if valor:
            d[nome] = valor.strip()
        else:
            d.pop(nome, None)
        p = caminho()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(d, f)
        os.replace(tmp, p)


def estado() -> list[dict]:
    d = _ler()
    out = []
    for nome, rotulo in NOMES.items():
        env = bool(os.environ.get("BX_" + nome.upper()))
        v = os.environ.get("BX_" + nome.upper()) or d.get(nome)
        item = {"nome": nome, "rotulo": rotulo, "definido": bool(v), "origem": "ambiente" if env else ("cofre" if v else None),
                "segredo": nome in SEGREDOS}
        if v and nome not in SEGREDOS:
            item["valor"] = v   # URLs não são segredo
        out.append(item)
    return out


def chatwoot_token() -> str | None:
    from bx.settings import get_settings
    t = get_settings().chatwoot_token
    return t.get_secret_value() if t else get("chatwoot_token")
