"""A IA responde de verdade? Testa a chave (não só se ela existe) e diz em uma frase o que falta. Resultado em memória:
10 min quando está bem, 30 s quando está mal, para a tela mudar logo depois de trocar a chave ou pôr crédito."""
from __future__ import annotations

import hashlib
import os
import time

import httpx

from bx import cofre
from bx.settings import get_settings

_cache: dict[str, tuple[float, str, bool, str]] = {}
_http_factory = None   # testes


def motivo_opus(e: Exception) -> str:
    t = (getattr(e, "message", "") or str(e)).lower()
    if "credit balance" in t:
        return "a conta da Anthropic está sem crédito"
    if getattr(e, "status_code", 0) in (401, 403):
        return "a Anthropic recusou a chave"
    return f"o Opus não atendeu ({getattr(e, 'status_code', None) or type(e).__name__})"


def _http() -> httpx.Client:
    return _http_factory() if _http_factory else httpx.Client(timeout=8, verify=os.environ.get("SSL_CERT_FILE") or True)


def _com_cache(nome: str, chave: str, f) -> tuple[bool, str]:
    h, agora = hashlib.sha256(chave.encode()).hexdigest(), time.monotonic()
    c = _cache.get(nome)
    if c and c[1] == h and agora - c[0] < (600 if c[2] else 30):
        return c[2], c[3]
    ok, txt = f()
    _cache[nome] = (agora, h, ok, txt)
    return ok, txt


def plat() -> tuple[bool, str]:
    s = get_settings()
    k = s.binary_plat_key.get_secret_value() if s.binary_plat_key else cofre.get("binary_plat_key")
    if not k:
        return False, "Falta a chave da Binary plat."

    def f():
        url = (cofre.get("binary_plat_url") or s.binary_plat_url).rstrip("/")
        try:
            with _http() as h:
                st = h.get(url + "/models", headers={"Authorization": f"Bearer {k}", "x-api-key": k}).status_code
        except httpx.HTTPError:
            return False, "A Binary plat não respondeu agora."
        if st in (401, 403):
            return False, "A Binary plat recusou a chave guardada. Gere uma nova na plat e troque aqui."
        return (True, "Chave testada agora, respondendo.") if st == 200 else (False, f"A Binary plat respondeu com erro {st}.")
    ok, txt = _com_cache("plat", k, f)
    from bx.executor.binaryplat import ULTIMA
    if ok and not ULTIMA["ok"] and time.monotonic() - ULTIMA["em"] < 1800:   # aceita a chave, mas o último pedido de texto falhou
        return False, ("A Binary plat aceita a chave, mas ainda está baixando os modelos." if ULTIMA["erro"] == "baixando"
                       else "A Binary plat aceita a chave, mas não escreveu no último pedido. O problema está no servidor dela.")
    return ok, txt


def opus() -> tuple[bool, str]:
    k = cofre.get("anthropic_key")
    if not k:
        return False, "Sem chave da Anthropic: se a plat parar, a IA para."

    def f():   # a consulta grátis não mostra falta de crédito: só um pedido mínimo mostra
        try:
            with _http() as h:
                r = h.post("https://api.anthropic.com/v1/messages", headers={"x-api-key": k, "anthropic-version": "2023-06-01"},
                           json={"model": "claude-haiku-5-5", "max_tokens": 1, "messages": [{"role": "user", "content": "oi"}]})
        except httpx.HTTPError:
            return False, "A Anthropic não respondeu agora."
        if r.status_code == 200:
            return True, "Testado agora, respondendo."
        if "credit balance" in r.text:
            return False, "A conta da Anthropic está sem crédito. Ponha crédito em console.anthropic.com."
        return False, "A Anthropic recusou a chave." if r.status_code in (401, 403) else f"A Anthropic respondeu com erro {r.status_code}."
    return _com_cache("opus", k, f)
