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


# ------------------------------------------------------------------ importação de arquivo (handoffs, .env)
import re as _re
import zipfile as _zip
import io as _io

MAPA = {"CHATWOOT_API_TOKEN": "chatwoot_token", "CHATWOOT_TOKEN": "chatwoot_token", "META_ACCESS_TOKEN": "meta_token",
        "GRAPH_API_TOKEN": "meta_token", "WHATSAPP_TOKEN": "meta_token", "ANTHROPIC_API_KEY": "anthropic_key"}
_LINHA = _re.compile(r"\b(" + "|".join(MAPA) + r")\b\s*[=:]\s*[\"']?([A-Za-z0-9_\-\.]{12,})")
_FALSOS = ("xxx", "changeme", "seu_token", "your_", "example", "placeholder")


def candidatos(nome: str, dados: bytes) -> dict[str, list[str]]:
    """Nome do segredo -> valores encontrados (na ordem, sem repetir). Lê .md/.txt/.env/.yaml/.json e .zip com eles."""
    textos: list[str] = []
    if nome.lower().endswith(".zip"):
        with _zip.ZipFile(_io.BytesIO(dados)) as z:
            for i in z.infolist()[:2000]:
                if i.file_size < 2_000_000 and _re.search(r"\.(md|txt|env|ya?ml|json|example|sh|py|cfg|ini)$|(^|/)\.env", i.filename, _re.I):
                    textos.append(z.read(i).decode("utf-8", "ignore"))
    else:
        textos.append(dados.decode("utf-8", "ignore"))
    out: dict[str, list[str]] = {}
    for t in textos:
        for chave, valor in _LINHA.findall(t):
            if any(f in valor.lower() for f in _FALSOS):
                continue
            lst = out.setdefault(MAPA[chave], [])
            if valor not in lst:
                lst.append(valor)
    return out


def validar(nome: str, valor: str, http) -> bool:
    """Testa o token no serviço antes de guardar (falha fechado: erro de rede conta como inválido)."""
    from bx.settings import get_settings
    try:
        if nome == "chatwoot_token":
            r = http.get(get_settings().chatwoot_url.rstrip("/") + "/api/v1/profile", headers={"api_access_token": valor})
        elif nome == "meta_token":
            r = http.get("https://graph.facebook.com/v21.0/me", headers={"Authorization": f"Bearer {valor}"})
        elif nome == "anthropic_key":
            r = http.get("https://api.anthropic.com/v1/models", headers={"x-api-key": valor, "anthropic-version": "2023-06-01"})
        else:
            return False
        return r.status_code == 200
    except Exception:
        return False
