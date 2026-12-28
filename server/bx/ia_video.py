"""Roteiro de vídeo sempre com o Opus (decisão do dono), qualquer que seja o motor da IA Geral.

Mesmo contrato do roteiro da Fábrica (gancho, cenas, CTA, legenda, hashtags). O roteiro aparece como cartão no
chat; publicar continua exigindo o "aprovado" explícito do dono na Fábrica. Sem chave da Anthropic: falha fechado
(não cai para outro modelo)."""
from __future__ import annotations

import json
import uuid

MODELO = "claude-opus-5-5"
_client_factory = None   # testes substituem

FERRAMENTA = {
    "name": "roteiro_video",
    "description": "Escreve um roteiro de vídeo com o Claude Opus (sempre Opus): gancho, cenas com narração e visual, CTA, "
                   "legenda e hashtags. Mostra como cartão ao dono. Use dados lidos antes (vertical, aprendizados).",
    "input_schema": {"type": "object", "properties": {
        "tema": {"type": "string"}, "vertical": {"type": "string"},
        "formato": {"type": "string", "enum": ["reels", "shorts", "youtube", "stories"]},
        "duracao_s": {"type": "integer", "minimum": 10, "maximum": 600},
        "publico": {"type": "string"}, "objetivo": {"type": "string"}, "contexto": {"type": "string",
                                                                                   "description": "fatos e números a usar"}},
        "required": ["tema", "formato"]},
}

_SCHEMA = {"type": "object", "additionalProperties": False, "properties": {
    "titulo": {"type": "string"}, "gancho": {"type": "string"},
    "cenas": {"type": "array", "items": {"type": "object", "additionalProperties": False, "properties": {
        "segundos": {"type": "integer"}, "narracao": {"type": "string"}, "visual": {"type": "string"}, "texto_tela": {"type": "string"}},
        "required": ["segundos", "narracao", "visual", "texto_tela"]}},
    "cta": {"type": "string"}, "legenda": {"type": "string"}, "hashtags": {"type": "array", "items": {"type": "string"}},
    "afirmacoes_a_checar": {"type": "array", "items": {"type": "string"}}},
    "required": ["titulo", "gancho", "cenas", "cta", "legenda", "hashtags", "afirmacoes_a_checar"]}

SISTEMA = """Você é roteirista de vídeos curtos da Binary XZ. Escreva em português do Brasil, frases faladas e curtas.
Gancho nos 2 primeiros segundos. Uma ideia por cena. Nada de promessa de retorno financeiro, garantia ou número que
não esteja no contexto: liste em afirmacoes_a_checar tudo que precisa de fonte. Respeite a duração pedida."""


def _client():
    if _client_factory:
        return _client_factory()
    from bx import cofre
    chave = cofre.get("anthropic_key")
    if not chave:
        raise RuntimeError("roteiro de vídeo usa o Opus: falta a chave da Anthropic no cofre (Integrações › Cofre)")
    import anthropic
    return anthropic.Anthropic(api_key=chave, max_retries=2, timeout=600)


def roteiro(a: dict) -> dict:
    pedido = {k: a.get(k) for k in ("tema", "vertical", "formato", "duracao_s", "publico", "objetivo", "contexto") if a.get(k)}
    r = _client().beta.messages.create(
        model=MODELO, max_tokens=8000, system=SISTEMA,
        messages=[{"role": "user", "content": "Pedido:\n" + json.dumps(pedido, ensure_ascii=False)}],
        thinking={"type": "adaptive"}, output_config={"effort": "high", "format": {"type": "json_schema", "schema": _SCHEMA}},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    if r.stop_reason in ("refusal", "schema_enforcement_failed", "max_tokens"):
        raise RuntimeError(f"o Opus não concluiu o roteiro ({r.stop_reason})")
    texto = "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", None) == "text")
    d = json.loads(texto)
    return {"id": uuid.uuid4().hex[:12], "tipo": "roteiro", "modelo": MODELO, "formato": pedido.get("formato"),
            "titulo": str(d.get("titulo") or pedido["tema"])[:160], "gancho": str(d.get("gancho", ""))[:300],
            "cenas": [{k: (str(c.get(k, ""))[:600] if k != "segundos" else int(c.get("segundos") or 0)) for k in ("segundos", "narracao", "visual", "texto_tela")}
                      for c in (d.get("cenas") or [])[:30]],
            "cta": str(d.get("cta", ""))[:300], "legenda": str(d.get("legenda", ""))[:2200],
            "hashtags": [str(h)[:60] for h in (d.get("hashtags") or [])[:30]],
            "checar": [str(x)[:300] for x in (d.get("afirmacoes_a_checar") or [])[:20]]}
