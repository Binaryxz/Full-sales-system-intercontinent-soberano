"""Aviso de operação crítica no WhatsApp do dono.

Quando a IA Geral propõe uma ação, ou o executor deixa itens aguardando aprovação, o dono recebe uma mensagem no
WhatsApp com o resumo e o link da tela de aprovação. A aprovação continua só na tela, logada: a mensagem avisa, não
aprova nada (falha fechada: se o WhatsApp falhar, nada é liberado nem bloqueado, só não há aviso).

O número fica no cofre (`aprovacao_whatsapp`), nunca no repositório nem nas variáveis públicas do Flux. O envio usa o
WhatsApp Cloud API com o token e o Phone Number ID do cofre. Fora da janela de 24h a Meta só aceita modelo aprovado: se
não houver janela aberta, o aviso sai pelo modelo `bx_aprovacao_dono` (ou o de `aprovacao_template` no cofre) (um parâmetro no corpo: o texto do aviso).
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time

import httpx

from bx import cofre

GRAPH = "https://graph.facebook.com/v21.0"
URL_APP = os.environ.get("BX_PUBLIC_URL", "https://bxsales.app.runonflux.io")
NUMERO_PADRAO = "+5511970642908"           # WhatsApp do dono, pedido por ele; o cofre sobrepõe
MODELO_PADRAO = "bx_aprovacao_dono:pt_BR"   # modelo UTILITY criado na WABA Binary XZ Europe ("-" no cofre desliga)
_ultimo: dict[str, float] = {}          # anti-spam: mesma chave no máximo a cada 10 min
_lock = threading.Lock()
_http_factory = None                    # testes substituem
enviados: list[dict] = []               # últimos avisos (sem número), para a tela e os testes


def _numero() -> str | None:
    v = cofre.get("aprovacao_whatsapp") or NUMERO_PADRAO
    if v.strip() == "-":            # "-" no cofre desliga os avisos
        return None
    n = re.sub(r"\D", "", v)
    return n if 10 <= len(n) <= 15 else None


def configurado() -> bool:
    return bool(_numero() and cofre.get("meta_token") and cofre.get("meta_phone_id"))


def _http() -> httpx.Client:
    if _http_factory:
        return _http_factory()
    return httpx.Client(timeout=20, verify=os.environ.get("SSL_CERT_FILE") or True)


def _enviar(texto: str) -> tuple[bool, str]:
    numero, token, phone = _numero(), cofre.get("meta_token"), cofre.get("meta_phone_id")
    if not (numero and token and phone):
        return False, "não configurado (falta número, token ou Phone ID no cofre)"
    h = {"Authorization": f"Bearer {token}"}
    with _http() as c:
        r = c.post(f"{GRAPH}/{phone}/messages", headers=h, json={
            "messaging_product": "whatsapp", "to": numero, "type": "text", "text": {"body": texto[:4000], "preview_url": True}})
        d = r.json() if r.content else {}
        if r.status_code < 400 and d.get("messages"):
            return True, "texto"
        modelo = cofre.get("aprovacao_template") or MODELO_PADRAO
        if modelo and modelo != "-":   # fora da janela de 24h: só modelo aprovado
            nome, _, lingua = modelo.partition(":")
            r = c.post(f"{GRAPH}/{phone}/messages", headers=h, json={
                "messaging_product": "whatsapp", "to": numero, "type": "template",
                "template": {"name": nome, "language": {"code": lingua or "pt_BR"},
                             "components": [{"type": "body", "parameters": [{"type": "text", "text": texto[:900]}]}]}})
            d2 = r.json() if r.content else {}
            if r.status_code < 400 and d2.get("messages"):
                return True, "modelo"
            d = d2
        erro = (d.get("error") or {})
        return False, f"{erro.get('code', r.status_code)}: {str(erro.get('message', ''))[:140]}"


def avisar(chave: str, titulo: str, resumo: str, caminho: str, *, ws_slug: str = "binary") -> None:
    """Dispara o aviso em segundo plano. Nunca levanta exceção e nunca bloqueia o chamador."""
    if not configurado():
        return
    agora = time.time()
    with _lock:
        if agora - _ultimo.get(chave, 0) < 600:
            return
        _ultimo[chave] = agora
    texto = (f"⚠️ bxsales · aprovação pendente ({ws_slug})\n\n*{titulo}*\n{resumo}\n\n"
             f"Aprovar ou recusar (com login): {URL_APP}{caminho}\n\nNada é executado sem a sua aprovação na tela.")

    def _vai():
        try:
            ok, via = _enviar(texto)
        except Exception as e:   # noqa: BLE001 — aviso nunca derruba nada
            ok, via = False, type(e).__name__
        enviados.append({"chave": chave, "titulo": titulo, "ok": ok, "via": via, "quando": time.strftime("%Y-%m-%d %H:%M:%S")})
        del enviados[:-50]
        print(f"[aprovacao_whatsapp] {chave}: {'enviado' if ok else 'falhou'} ({via})", file=sys.stderr, flush=True)
    if _http_factory:
        _vai()
    else:
        threading.Thread(target=_vai, daemon=True).start()
