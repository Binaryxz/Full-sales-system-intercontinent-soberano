"""Guarda o snapshot separado por workspace, pelo mapa conta do Chatwoot → workspace."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session as Db

from bx.db.models import ScanSnapshot, Workspace
from bx.scanner.chatwoot import achados


def account_map(spec: str) -> dict[int, str]:
    out = {}
    for par in (spec or "").split(","):
        if "=" in par:
            a, w = par.split("=", 1)
            if a.strip().isdigit():
                out[int(a.strip())] = w.strip()
    return out


def split(snap: dict, mapping: dict[int, str]) -> dict[str, dict]:
    """Snapshot completo → {workspace_slug: snapshot só com as contas dele}. Conta sem mapa é descartada."""
    out: dict[str, dict] = {}
    for slug in set(mapping.values()):
        contas = {a for a, w in mapping.items() if w == slug}
        caixas = [i for i in snap.get("inboxes", []) if i.get("account_id") in contas]
        ids = {i["id"] for i in caixas}
        part = {
            "generated_at": snap.get("generated_at"), "source": snap.get("source"), "window_days": snap.get("window_days", 0),
            "accounts": [a for a in snap.get("accounts", []) if a.get("id") in contas],
            "inboxes": caixas,
            "openings": [o for o in snap.get("openings", []) if o.get("account_id") in contas],
            "labels": {k: v for k, v in (snap.get("labels") or {}).items() if int(k) in contas},
            "stages": {k: v for k, v in (snap.get("stages") or {}).items() if int(k) in contas},
            "calls": {k: v for k, v in (snap.get("calls") or {}).items() if int(k) in contas},
            "meta_numbers": [n for n in snap.get("meta_numbers", []) if n.get("inbox_id") in ids],
            "meta_templates": [t for t in snap.get("meta_templates", [])
                               if t.get("waba_id") in {i.get("waba_id") for i in caixas}],
            "conversations": [c for c in snap.get("conversations", []) if c.get("account_id") in contas],
        }
        part["findings"] = achados(part)
        if part["accounts"]:
            out[slug] = part
    return out


def save(db: Db, ws: Workspace, part: dict, actor: str) -> ScanSnapshot:
    conversas = part.pop("conversations", [])
    try:
        gerado = datetime.fromisoformat(part.get("generated_at"))
    except (TypeError, ValueError):
        gerado = datetime.now(timezone.utc)
    row = ScanSnapshot(workspace_id=ws.id, source=str(part.get("source") or "chatwoot")[:200],
                       window_days=int(part.get("window_days") or 0), generated_at=gerado, summary=part,
                       conversations=conversas, created_by=actor)
    db.add(row)
    db.flush()
    return row


def resumo_conversa(c: dict) -> dict:
    return {k: c.get(k) for k in ("account_id", "inbox_id", "id", "status", "labels", "contato", "telefone", "email",
                                  "iniciada_por", "ultima_atividade", "classes", "sem_resposta_nossa", "atributos")} | {
        "ultima": (c.get("historico") or [{}])[-1].get("texto", "")[:160], "mensagens": len(c.get("historico") or [])}
