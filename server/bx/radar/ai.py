"""Resumo por IA das mudanças em páginas de concorrentes.

Só texto público de sites de concorrentes vai para o modelo (nada de cliente, conversa ou dado interno).
Segue o modo da integração `radar_ai` e os kill switches: off → nada; dry_run → registra o que enviaria;
on → chama a API. Falha da IA nunca bloqueia a coleta: o diff fica registrado sem resumo.
"""
from __future__ import annotations

from typing import Callable

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx.db.models import IntegrationSetting, KillSwitchRow, Workspace
from bx.settings import get_settings

PROMPT = ("Você é analista de inteligência competitiva da Binary. Abaixo está o diff (linhas + adicionadas, - removidas) "
          "da página '{kind}' do concorrente {name}. Em até 3 linhas em português: o que mudou de relevante "
          "(preço, produto, público, mercado, parceria, contratação) e por que importa para o {products}. "
          "Se for só mudança cosmética, responda apenas: 'Sem mudança relevante.'")
Summarizer = Callable[[str, str, str, str], str]


def mode(db: Db, ws: Workspace) -> str:
    killed = db.scalar(select(KillSwitchRow.id).where(
        KillSwitchRow.workspace_id == ws.id, KillSwitchRow.released_at.is_(None),
        (KillSwitchRow.scope == "workspace") | ((KillSwitchRow.scope == "integration") & (KillSwitchRow.value == "radar_ai"))))
    if killed:
        return "off"
    row = db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id,
                                                     IntegrationSetting.integration == "radar_ai"))
    return row.mode if row else "off"


def http_summarizer(client: httpx.Client | None = None) -> Summarizer | None:
    s = get_settings()
    if not s.radar_ai_key:
        return None
    http = client or httpx.Client(timeout=60)
    headers = {"Authorization": f"Bearer {s.radar_ai_key.get_secret_value()}"}

    def run(name: str, kind: str, products: str, diff: str) -> str:
        r = http.post(f"{s.radar_ai_url.rstrip('/')}/chat/completions", headers=headers, json={
            "model": s.radar_ai_model, "temperature": 0.2, "max_tokens": 220,
            "messages": [{"role": "system", "content": PROMPT.format(kind=kind, name=name, products=products)},
                         {"role": "user", "content": diff[:12000]}]})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()[:1500]
    return run


def analyst_for(db: Db, ws: Workspace, client: httpx.Client | None = None):
    """Função (system, user) -> texto, conforme o modo; None quando off ou sem chave."""
    m = mode(db, ws)
    if m == "off":
        return None, m
    if m in ("dry_run", "shadow"):
        return (lambda system, user: f"[{m}] narrativa não gerada; enviaria {len(user)} caracteres de dados públicos."), m
    s = get_settings()
    if not s.radar_ai_key:
        return None, "sem_chave"
    http = client or httpx.Client(timeout=120)

    def run(system: str, user: str) -> str:
        r = http.post(f"{s.radar_ai_url.rstrip('/')}/chat/completions",
                      headers={"Authorization": f"Bearer {s.radar_ai_key.get_secret_value()}"},
                      json={"model": s.radar_ai_model, "temperature": 0.2, "max_tokens": 1200,
                            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()[:8000]
    return run, m


def summarizer_for(db: Db, ws: Workspace, factory: Callable[[], Summarizer | None] = http_summarizer) -> Summarizer | None:
    m = mode(db, ws)
    if m == "off":
        return None
    if m in ("dry_run", "shadow"):
        return lambda name, kind, products, diff: f"[{m}] resumo não gerado; enviaria {len(diff.splitlines())} linhas de diff público."
    return factory()
