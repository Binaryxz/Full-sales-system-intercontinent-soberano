"""Ingestão read-only de conversas (Chatwoot e Wati) para o modelo canônico.

Idempotente: pessoa e conversa são resolvidas por `IdentityMapping` (sistema + ID externo) e a
mensagem tem chave única (workspace, sistema, ID externo). Rodar duas vezes não duplica nada.

Origem das regras: agent_monitor/sources/chatwoot.py e sources/wati.py (tipos de mensagem,
autor robô x humano, telefone E.164). O filtro de robôs/ruído completo (filters.py) entra na
fatia 1b.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session as Db

from bx.db.models import Account, Conversation, IdentityMapping, Message, Person, Workspace
from bx.policy.voice import normalize_phone


@dataclass
class IngestReport:
    people_new: int = 0
    conversations_new: int = 0
    messages_new: int = 0
    messages_seen: int = 0
    skipped: list[str] = field(default_factory=list)


def _ts(v: Any) -> datetime:
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v, timezone.utc)
    if isinstance(v, str):
        return datetime.fromisoformat(v.replace("Z", "+00:00")).astimezone(timezone.utc)
    raise ValueError(f"data inválida: {v!r}")


def _mapped(db: Db, ws: Workspace, system: str, entity: str, ext: str) -> uuid.UUID | None:
    return db.scalar(select(IdentityMapping.internal_id).where(
        IdentityMapping.workspace_id == ws.id, IdentityMapping.system == system,
        IdentityMapping.entity == entity, IdentityMapping.external_id == ext))


def _map(db: Db, ws: Workspace, system: str, entity: str, ext: str, internal: uuid.UUID) -> None:
    db.add(IdentityMapping(workspace_id=ws.id, system=system, entity=entity, external_id=ext, internal_id=internal))


def _person(db: Db, ws: Workspace, system: str, ext_id: str, name: str | None, phone: str | None,
            email: str | None, company: str | None, rep: IngestReport) -> Person:
    pid = _mapped(db, ws, system, "person", ext_id)
    if pid:
        return db.get(Person, pid)
    p = None
    if phone:  # mesma pessoa vista por outro sistema (dedupe por telefone dentro do workspace)
        p = db.scalar(select(Person).where(Person.workspace_id == ws.id, Person.phone_e164 == phone))
    if p is None and email:
        p = db.scalar(select(Person).where(Person.workspace_id == ws.id, Person.email == email))
    if p is None:
        acc = None
        if company:
            acc = db.scalar(select(Account).where(Account.workspace_id == ws.id, Account.name == company))
            if acc is None:
                acc = Account(workspace_id=ws.id, name=company, source=system)
                db.add(acc)
                db.flush()
        p = Person(workspace_id=ws.id, account_id=acc.id if acc else None, name=name, phone_e164=phone, email=email)
        db.add(p)
        db.flush()
        rep.people_new += 1
    _map(db, ws, system, "person", ext_id, p.id)
    return p


def _add_message(db: Db, ws: Workspace, conv: Conversation, system: str, ext_id: str, direction: str,
                 author: str, body: str | None, at: datetime, status: str | None, rep: IngestReport) -> None:
    rep.messages_seen += 1
    stmt = pg_insert(Message).values(
        id=uuid.uuid4(), workspace_id=ws.id, conversation_id=conv.id, system=system, external_id=ext_id,
        direction=direction, author_kind=author, body=body, sent_at=at, status=status,
    ).on_conflict_do_nothing(index_elements=["workspace_id", "system", "external_id"])
    if db.execute(stmt).rowcount:
        rep.messages_new += 1
        if direction == "in" and (conv.last_inbound_at is None or at > conv.last_inbound_at):
            conv.last_inbound_at = at
        if direction == "out" and (conv.last_outbound_at is None or at > conv.last_outbound_at):
            conv.last_outbound_at = at


CHATWOOT_AUTHOR = {"Contact": "contact", "User": "human", "AgentBot": "bot", "Captain::Assistant": "bot"}


def ingest_chatwoot(db: Db, ws: Workspace, conversations: Iterable[dict], base_url: str | None = None,
                    account_id: int | None = None) -> IngestReport:
    rep = IngestReport()
    for c in conversations:
        sender = (c.get("meta") or {}).get("sender") or {}
        if not sender.get("id"):
            rep.skipped.append(f"conversa {c.get('id')}: sem contato")
            continue
        attrs = sender.get("additional_attributes") or {}
        person = _person(db, ws, "chatwoot", str(sender["id"]), sender.get("name"),
                         normalize_phone(sender.get("phone_number")), (sender.get("email") or None),
                         attrs.get("company_name"), rep)
        cid = _mapped(db, ws, "chatwoot", "conversation", str(c["id"]))
        conv = db.get(Conversation, cid) if cid else None
        if conv is None:
            link = f"{base_url.rstrip('/')}/app/accounts/{account_id}/conversations/{c['id']}" if base_url and account_id else None
            conv = Conversation(workspace_id=ws.id, person_id=person.id, channel=_cw_channel(c), system="chatwoot",
                                deep_link=link)
            db.add(conv)
            db.flush()
            _map(db, ws, "chatwoot", "conversation", str(c["id"]), conv.id)
            rep.conversations_new += 1
        conv.status, conv.labels = c.get("status"), list(c.get("labels") or [])
        for m in c.get("messages") or []:
            mt = m.get("message_type")
            if m.get("private") or mt == 2:     # nota interna e atividade não são conversa
                continue
            direction = "in" if mt == 0 else "out"
            author = CHATWOOT_AUTHOR.get(m.get("sender_type") or "", "system" if direction == "out" else "contact")
            _add_message(db, ws, conv, "chatwoot", str(m["id"]), direction, author, m.get("content"),
                         _ts(m["created_at"]), m.get("status"), rep)
    return rep


def _cw_channel(c: dict) -> str:
    ch = ((c.get("meta") or {}).get("channel") or "").lower()
    for key, name in (("whatsapp", "whatsapp"), ("email", "email"), ("instagram", "instagram"), ("api", "whatsapp")):
        if key in ch:
            return name
    return "whatsapp"


def ingest_wati(db: Db, ws: Workspace, contacts: Iterable[dict], messages_by_wa_id: dict[str, list[dict]]) -> IngestReport:
    rep = IngestReport()
    for ct in contacts:
        wa = str(ct.get("wAid") or ct.get("wa_id") or ct.get("phone") or "")
        phone = normalize_phone("+" + wa.lstrip("+")) if wa else None
        if not phone:
            rep.skipped.append("contato sem telefone")
            continue
        person = _person(db, ws, "wati", wa, ct.get("fullName") or ct.get("name"), phone, None, None, rep)
        cid = _mapped(db, ws, "wati", "conversation", wa)
        conv = db.get(Conversation, cid) if cid else None
        if conv is None:
            conv = Conversation(workspace_id=ws.id, person_id=person.id, channel="whatsapp", system="wati")
            db.add(conv)
            db.flush()
            _map(db, ws, "wati", "conversation", wa, conv.id)
            rep.conversations_new += 1
        for m in messages_by_wa_id.get(wa, []):
            if m.get("eventType") not in ("message", "broadcastMessage"):
                continue
            out = bool(m.get("owner")) or m.get("eventType") == "broadcastMessage"
            author = ("human" if m.get("operatorName") else "bot") if out else "contact"
            _add_message(db, ws, conv, "wati", str(m["id"]), "out" if out else "in", author, m.get("text"),
                         _ts(m["created"]), m.get("statusString"), rep)
    return rep
