"""Rotas da fatia 1. Tudo de negócio fica sob /api/w/{ws_slug}/... e passa por `scoped`."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session as Db

from bx.api.deps import Scope, current_user, scoped
from bx.auth.core import COOKIE, PERMISSIONS, audit, can, change_password, Throttled, login, logout, role_in
from bx.db.models import (READINESS, Account, AuditEvent, CatalogItemRow, Consent, Conversation, Experiment, Front,
                          IntegrationSetting, KillSwitchRow, Membership, Message, Person, PlayRunRow, Suppression, User,
                          Workspace)
from bx.db.session import get_db
from bx.settings import get_settings

router = APIRouter(prefix="/api")


# ---- saúde e autenticação ------------------------------------------------------------------------
@router.get("/health")
def health(db: Db = Depends(get_db)) -> dict:
    db.execute(select(1))
    return {"status": "ok", "env": get_settings().env}


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


@router.post("/auth/login")
def do_login(body: LoginIn, request: Request, response: Response, db: Db = Depends(get_db)) -> dict:
    s = get_settings()
    try:
        res = login(db, body.email, body.password, s.session_hours, request.client.host if request.client else None,
                    s.login_max_attempts)
    except Throttled:
        db.commit()
        raise HTTPException(429, "muitas tentativas; aguarde 15 minutos", headers={"Retry-After": "900"})
    if res is None:
        db.commit()  # grava a tentativa falha mesmo devolvendo erro
        raise HTTPException(401, "e-mail ou senha inválidos")
    user, token = res
    response.set_cookie(COOKIE, token, httponly=True, secure=s.cookie_secure, samesite="strict",
                        max_age=s.session_hours * 3600, path="/")
    return _me(user, db)


class CodigoIn(BaseModel):
    codigo: str = Field(max_length=80)
    senha: str = Field(min_length=12, max_length=256)


@router.post("/auth/definir-senha")
def definir_senha(body: CodigoIn, request: Request, db: Db = Depends(get_db)) -> dict:
    """Senha nova do admin com o código de uso único; depois a pessoa entra normalmente."""
    from bx.auth import codigo_unico
    user = codigo_unico.definir(db, body.codigo, body.senha, request.client.host if request.client else None)
    if user is None:
        raise HTTPException(403, "código inválido, vencido ou já usado")
    db.commit()
    return {"ok": True, "email": user.email}


@router.post("/auth/logout")
def do_logout(request: Request, response: Response, user: User = Depends(current_user), db: Db = Depends(get_db)) -> dict:
    logout(db, request.cookies.get(COOKIE))
    audit(db, user.email, "auth.logout")
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


def _me(user: User, db: Db) -> dict:
    wss = db.scalars(select(Workspace).order_by(Workspace.is_demo, Workspace.slug)).all()
    out = []
    for ws in wss:
        role = role_in(user, ws, db)
        if role:
            out.append({"slug": ws.slug, "name": ws.name, "is_demo": ws.is_demo, "role": role,
                        "permissions": sorted(p for p in PERMISSIONS if can(role, p))})
    return {"email": user.email, "name": user.name, "superadmin": bool(user.is_superadmin), "workspaces": out}


class PasswordIn(BaseModel):
    current: str = Field(max_length=256)
    new: str = Field(min_length=12, max_length=256)


@router.post("/auth/password")
def do_password(body: PasswordIn, request: Request, user: User = Depends(current_user), db: Db = Depends(get_db)) -> dict:
    if body.new == body.current:
        raise HTTPException(422, "a nova senha precisa ser diferente da atual")
    if not change_password(db, user, body.current, body.new, request.cookies.get(COOKIE)):
        db.commit()
        raise HTTPException(403, "senha atual incorreta")
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user), db: Db = Depends(get_db)) -> dict:
    return _me(user, db)


# ---- visão executiva -------------------------------------------------------------------------------
def _metric(key, label, value, definition, window, source, unit="count"):
    return {"key": key, "label": label, "value": value, "definition": definition, "window": window,
            "source": source, "unit": unit, "updated_at": datetime.now(timezone.utc).isoformat()}


@router.get("/w/{ws_slug}/overview")
def overview(days: int = Query(7, ge=1, le=92), sc: Scope = Depends(scoped())) -> dict:
    db, ws = sc.db, sc.ws
    since = datetime.now(timezone.utc) - timedelta(days=days)
    q = lambda stmt: db.scalar(stmt) or 0  # noqa: E731
    inbound = q(select(func.count()).select_from(Message).where(Message.workspace_id == ws.id, Message.direction == "in",
                                                                 Message.sent_at >= since))
    outbound = q(select(func.count()).select_from(Message).where(Message.workspace_id == ws.id, Message.direction == "out",
                                                                  Message.sent_at >= since))
    human_out = q(select(func.count()).select_from(Message).where(Message.workspace_id == ws.id, Message.direction == "out",
                                                                   Message.author_kind == "human", Message.sent_at >= since))
    waiting = q(select(func.count()).select_from(Conversation).where(
        Conversation.workspace_id == ws.id, Conversation.last_inbound_at.is_not(None),
        or_(Conversation.last_outbound_at.is_(None), Conversation.last_outbound_at < Conversation.last_inbound_at)))
    win = f"últimos {days} dias"
    metrics = [
        _metric("accounts", "Contas", q(select(func.count()).select_from(Account).where(Account.workspace_id == ws.id)),
                "Contas distintas no workspace (deduplicadas por nome dentro da fonte).", "acumulado", "plataforma"),
        _metric("people", "Pessoas", q(select(func.count()).select_from(Person).where(Person.workspace_id == ws.id)),
                "Pessoas distintas (dedupe por telefone E.164 e e-mail).", "acumulado", "plataforma"),
        _metric("inbound", "Mensagens recebidas", inbound, "Mensagens de contatos, sem notas internas e atividades.",
                win, "chatwoot"),
        _metric("outbound", "Mensagens enviadas", outbound, "Mensagens nossas (humano, robô ou template).", win, "chatwoot"),
        _metric("human_share", "Respostas humanas", human_out, "Mensagens enviadas por atendente humano.", win, "chatwoot"),
        _metric("waiting", "Aguardando resposta", waiting,
                "Conversas cuja última mensagem é do contato (sem resposta nossa depois).", "agora", "chatwoot"),
        _metric("suppressed", "Supressões", q(select(func.count()).select_from(Suppression).where(Suppression.workspace_id == ws.id)),
                "Chaves com opt-out ou não-ligar (todas as campanhas respeitam).", "acumulado", "plataforma"),
        _metric("consents", "Consentimentos ativos", q(select(func.count()).select_from(Consent).where(
            Consent.workspace_id == ws.id, Consent.status == "granted")),
                "Consentimentos vigentes (qualquer canal e finalidade).", "agora", "plataforma"),
    ]
    fronts = db.scalars(select(Front).where(Front.workspace_id == ws.id)).all()
    by_state: dict[str, int] = {}
    for f in fronts:
        by_state[f.state] = by_state.get(f.state, 0) + 1
    integrations = [{"integration": i.integration, "mode": i.mode}
                    for i in db.scalars(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id)
                                        .order_by(IntegrationSetting.integration))]
    kills = db.scalar(select(func.count()).select_from(KillSwitchRow).where(KillSwitchRow.workspace_id == ws.id,
                                                                           KillSwitchRow.released_at.is_(None))) or 0
    daily = db.execute(select(func.date_trunc("day", Message.sent_at).label("d"), Message.direction, func.count())
                       .where(Message.workspace_id == ws.id, Message.sent_at >= since)
                       .group_by("d", Message.direction).order_by("d")).all()
    series: dict[str, dict] = {}
    for d, direction, n in daily:
        k = d.date().isoformat()
        series.setdefault(k, {"day": k, "in": 0, "out": 0})[direction] = n
    return {"workspace": {"slug": ws.slug, "name": ws.name, "is_demo": ws.is_demo}, "window_days": days,
            "metrics": metrics, "fronts_by_state": by_state, "integrations": integrations,
            "active_kill_switches": kills, "daily_messages": list(series.values()),
            "not_yet_measured": ["reuniões realizadas", "propostas", "pipeline", "receita", "custo de IA"]}


# ---- matriz de frentes -------------------------------------------------------------------------------
def _front(f: Front) -> dict:
    done = sum(1 for k in READINESS if f.readiness.get(k))
    return {"id": str(f.id), "product": {"code": f.product.code, "name": f.product.name},
            "market": {"code": f.market.code, "name": f.market.name}, "state": f.state, "readiness": f.readiness,
            "readiness_done": done, "readiness_total": len(READINESS), "ready": done == len(READINESS),
            "authorized_daily_volume": f.authorized_daily_volume, "owner": f.owner, "next_decision": f.next_decision,
            "note": f.note, "updated_at": f.updated_at.isoformat() if f.updated_at else None}


@router.get("/w/{ws_slug}/fronts")
def fronts(sc: Scope = Depends(scoped())) -> dict:
    rows = sc.db.scalars(select(Front).where(Front.workspace_id == sc.ws.id)).all()
    rows.sort(key=lambda f: (f.product.code, f.market.code))
    return {"readiness_criteria": list(READINESS), "fronts": [_front(f) for f in rows]}


class FrontPatch(BaseModel):
    state: Literal["radar", "principal", "exploratoria", "pausada", "bloqueada"] | None = None
    readiness: dict[str, bool] | None = None
    authorized_daily_volume: int | None = Field(None, ge=0, le=100000)
    owner: str | None = Field(None, max_length=120)
    next_decision: str | None = Field(None, max_length=2000)


@router.patch("/w/{ws_slug}/fronts/{front_id}")
def patch_front(front_id: uuid.UUID, body: FrontPatch, sc: Scope = Depends(scoped("fronts.write"))) -> dict:
    f = sc.db.scalar(select(Front).where(Front.id == front_id, Front.workspace_id == sc.ws.id))
    if f is None:
        raise HTTPException(404, "frente não encontrada")
    before = _front(f)
    if body.readiness is not None:
        unknown = set(body.readiness) - set(READINESS)
        if unknown:
            raise HTTPException(422, f"critério desconhecido: {', '.join(sorted(unknown))}")
        f.readiness = {**f.readiness, **body.readiness}
    for k in ("state", "owner", "next_decision"):
        v = getattr(body, k)
        if v is not None:
            setattr(f, k, v)
    if body.authorized_daily_volume is not None:
        if body.authorized_daily_volume > 0 and not all(f.readiness.get(k) for k in READINESS):
            raise HTTPException(409, "volume só pode ser autorizado com todos os critérios de prontidão completos")
        if body.authorized_daily_volume > 0 and f.state in ("pausada", "bloqueada", "radar"):
            raise HTTPException(409, f"frente em estado '{f.state}' não recebe volume")
        f.authorized_daily_volume = body.authorized_daily_volume
    if f.state in ("pausada", "bloqueada", "radar"):
        f.authorized_daily_volume = 0
    sc.db.flush()
    after = _front(f)
    audit(sc.db, sc.user.email, "front.update", workspace_id=sc.ws.id, target=str(f.id),
          detail={"before": {k: before[k] for k in ("state", "authorized_daily_volume", "readiness_done")},
                  "after": {k: after[k] for k in ("state", "authorized_daily_volume", "readiness_done")}})
    return after


# ---- contas e pessoas 360 -------------------------------------------------------------------------------
@router.get("/w/{ws_slug}/accounts")
def accounts(q: str | None = Query(None, max_length=120), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
             sc: Scope = Depends(scoped())) -> dict:
    stmt = select(Account).where(Account.workspace_id == sc.ws.id)
    if q:
        stmt = stmt.where(Account.name.ilike(f"%{q}%"))
    total = sc.db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = sc.db.scalars(stmt.order_by(Account.name).limit(limit).offset(offset)).all()
    counts = dict(sc.db.execute(select(Person.account_id, func.count()).where(
        Person.account_id.in_([a.id for a in rows])).group_by(Person.account_id)).all()) if rows else {}
    return {"total": total, "items": [{"id": str(a.id), "name": a.name, "country": a.country, "source": a.source,
                                       "score": a.score, "owner": a.owner, "people": counts.get(a.id, 0)} for a in rows]}


def _mask_phone(p: str | None) -> str | None:
    return None if not p else p[:4] + "•" * max(0, len(p) - 7) + p[-3:]


@router.get("/w/{ws_slug}/accounts/{account_id}")
def account_360(account_id: uuid.UUID, sc: Scope = Depends(scoped())) -> dict:
    db, ws = sc.db, sc.ws
    a = db.scalar(select(Account).where(Account.id == account_id, Account.workspace_id == ws.id))
    if a is None:
        raise HTTPException(404, "conta não encontrada")
    people = db.scalars(select(Person).where(Person.account_id == a.id, Person.workspace_id == ws.id)).all()
    pids = [p.id for p in people]
    convs = db.scalars(select(Conversation).where(Conversation.person_id.in_(pids), Conversation.workspace_id == ws.id)).all() if pids else []
    cids = [c.id for c in convs]
    msgs = db.scalars(select(Message).where(Message.conversation_id.in_(cids), Message.workspace_id == ws.id)
                      .order_by(Message.sent_at.desc()).limit(200)).all() if cids else []
    consents = db.scalars(select(Consent).where(Consent.person_id.in_(pids), Consent.workspace_id == ws.id)).all() if pids else []
    show_pii = sc.role in ("admin", "director", "operator")
    conv_by_id = {c.id: c for c in convs}
    audit(db, sc.user.email, "account.view", workspace_id=ws.id, target=str(a.id))
    return {
        "account": {"id": str(a.id), "name": a.name, "country": a.country, "source": a.source, "score": a.score,
                    "score_reasons": a.score_reasons, "owner": a.owner},
        "people": [{"id": str(p.id), "name": p.name, "persona": p.persona,
                    "phone": p.phone_e164 if show_pii else _mask_phone(p.phone_e164),
                    "email": p.email if show_pii else (p.email and "•••@" + p.email.split("@")[-1])} for p in people],
        "conversations": [{"id": str(c.id), "channel": c.channel, "system": c.system, "status": c.status, "labels": c.labels,
                           "last_inbound_at": c.last_inbound_at and c.last_inbound_at.isoformat(),
                           "last_outbound_at": c.last_outbound_at and c.last_outbound_at.isoformat(),
                           "human_takeover_until": c.human_takeover_until and c.human_takeover_until.isoformat(),
                           "deep_link": c.deep_link} for c in convs],
        "timeline": [{"at": m.sent_at.isoformat(), "direction": m.direction, "author": m.author_kind,
                      "channel": conv_by_id[m.conversation_id].channel, "body": m.body, "status": m.status} for m in msgs],
        "consents": [{"channel": c.channel, "purpose": c.purpose, "status": c.status, "jurisdiction": c.jurisdiction,
                      "granted_at": c.granted_at.isoformat(), "expires_at": c.expires_at and c.expires_at.isoformat()}
                     for c in consents],
        "pii_masked": not show_pii,
    }


# ---- catálogo de modelos, experimentos, plays, integrações e kill switch ---------------------------------
@router.get("/w/{ws_slug}/catalog")
def catalog(kind: str | None = Query(None, max_length=20), sc: Scope = Depends(scoped())) -> dict:
    stmt = select(CatalogItemRow).where(CatalogItemRow.workspace_id == sc.ws.id)
    if kind:
        stmt = stmt.where(CatalogItemRow.kind == kind)
    rows = sc.db.scalars(stmt.order_by(CatalogItemRow.kind, CatalogItemRow.key)).all()
    return {"items": [{"id": str(r.id), "kind": r.kind, "key": r.key, "version": r.version, "title": r.title,
                       "status": r.status, "product": r.product, "market": r.market, "channel": r.channel,
                       "language": r.language, "claims": r.claims, "source": r.source,
                       "approved_by": r.approved_by} for r in rows]}


@router.get("/w/{ws_slug}/catalog/{item_id}")
def catalog_item(item_id: uuid.UUID, sc: Scope = Depends(scoped())) -> dict:
    r = sc.db.scalar(select(CatalogItemRow).where(CatalogItemRow.id == item_id, CatalogItemRow.workspace_id == sc.ws.id))
    if r is None:
        raise HTTPException(404, "item não encontrado")
    return {"id": str(r.id), "kind": r.kind, "key": r.key, "title": r.title, "status": r.status, "content": r.content,
            "source": r.source, "claims": r.claims, "approved_by": r.approved_by,
            "approved_at": r.approved_at and r.approved_at.isoformat()}


class Decision(BaseModel):
    decision: Literal["approve", "reject"]
    comment: str = Field("", max_length=2000)


@router.post("/w/{ws_slug}/catalog/{item_id}/decision")
def catalog_decide(item_id: uuid.UUID, body: Decision, sc: Scope = Depends(scoped("catalog.approve"))) -> dict:
    r = sc.db.scalar(select(CatalogItemRow).where(CatalogItemRow.id == item_id, CatalogItemRow.workspace_id == sc.ws.id))
    if r is None:
        raise HTTPException(404, "item não encontrado")
    if r.claims and body.decision == "approve" and not body.comment.strip():
        raise HTTPException(422, "item com alegações comerciais: registre no comentário a evidência que as sustenta")
    r.status = "approved" if body.decision == "approve" else "rejected"
    r.approved_by, r.approved_at = sc.user.email, datetime.now(timezone.utc)
    audit(sc.db, sc.user.email, f"catalog.{body.decision}", workspace_id=sc.ws.id, target=f"{r.kind}:{r.key}:v{r.version}",
          detail={"comment": body.comment})
    return {"id": str(r.id), "status": r.status}


@router.get("/w/{ws_slug}/experiments")
def experiments(sc: Scope = Depends(scoped())) -> dict:
    rows = sc.db.scalars(select(Experiment).where(Experiment.workspace_id == sc.ws.id).order_by(Experiment.registered_at.desc())).all()
    return {"items": [{"id": str(e.id), "key": e.key, "hypothesis": e.hypothesis, "variable": e.variable, "status": e.status,
                       "primary_metric": e.primary_metric, "n_target": e.n_target, "decision_rule": e.decision_rule,
                       "result": e.result, "arms": [{"key": a.arm_key, "status": a.status, "is_control": a.is_control,
                                                     "weight": a.weight, "reason": a.status_reason} for a in e.arms]}
                      for e in rows]}


@router.get("/w/{ws_slug}/plays")
def plays(sc: Scope = Depends(scoped())) -> dict:
    rows = sc.db.scalars(select(PlayRunRow).where(PlayRunRow.workspace_id == sc.ws.id).order_by(PlayRunRow.id.desc()).limit(30)).all()
    return {"items": [{"id": r.id, "play": r.play, "trigger": r.trigger, "status": r.status,
                       "started_at": r.started_at.isoformat(), "finished_at": r.finished_at and r.finished_at.isoformat(),
                       "before": r.before, "after": r.after,
                       "steps": [{"position": s.position, "step": s.step, "status": s.status, "result": s.result,
                                  "ms": s.ms, "effect": s.effect} for s in r.steps]} for r in rows]}


@router.get("/w/{ws_slug}/kill-switches")
def kill_switches(sc: Scope = Depends(scoped())) -> dict:
    rows = sc.db.scalars(select(KillSwitchRow).where(KillSwitchRow.workspace_id == sc.ws.id)
                         .order_by(KillSwitchRow.created_at.desc()).limit(100)).all()
    return {"items": [{"id": str(k.id), "scope": k.scope, "value": k.value, "kinds": k.kinds, "reason": k.reason,
                       "created_by": k.created_by, "created_at": k.created_at.isoformat(),
                       "released_at": k.released_at and k.released_at.isoformat(), "released_by": k.released_by}
                      for k in rows]}


class KillIn(BaseModel):
    scope: Literal["workspace", "product", "market", "channel", "agent", "integration"]
    value: str = Field(min_length=1, max_length=80)
    kinds: list[Literal["first_touch", "followup", "reply", "call", "public_post", "dm", "proposal", "crm_write"]] = \
        ["first_touch", "followup", "call", "public_post", "dm"]
    reason: str = Field(min_length=3, max_length=2000)


@router.post("/w/{ws_slug}/kill-switches", status_code=201)
def kill_create(body: KillIn, sc: Scope = Depends(scoped("killswitch.write"))) -> dict:
    k = KillSwitchRow(workspace_id=sc.ws.id, scope=body.scope, value=body.value, kinds=sorted(set(body.kinds)),
                      reason=body.reason, created_by=sc.user.email)
    sc.db.add(k)
    sc.db.flush()
    audit(sc.db, sc.user.email, "killswitch.on", workspace_id=sc.ws.id, target=f"{body.scope}={body.value}",
          detail={"kinds": k.kinds, "reason": body.reason})
    return {"id": str(k.id)}


@router.post("/w/{ws_slug}/kill-switches/{kill_id}/release")
def kill_release(kill_id: uuid.UUID, sc: Scope = Depends(scoped("killswitch.write"))) -> dict:
    k = sc.db.scalar(select(KillSwitchRow).where(KillSwitchRow.id == kill_id, KillSwitchRow.workspace_id == sc.ws.id))
    if k is None:
        raise HTTPException(404, "kill switch não encontrado")
    if k.released_at is None:
        k.released_at, k.released_by = datetime.now(timezone.utc), sc.user.email
        audit(sc.db, sc.user.email, "killswitch.off", workspace_id=sc.ws.id, target=f"{k.scope}={k.value}")
    return {"id": str(k.id), "released_at": k.released_at.isoformat()}


@router.get("/w/{ws_slug}/audit")
def audit_log(limit: int = Query(100, ge=1, le=500), sc: Scope = Depends(scoped("audit.read"))) -> dict:
    rows = sc.db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == sc.ws.id).order_by(AuditEvent.id.desc()).limit(limit)).all()
    return {"items": [{"id": r.id, "at": r.at.isoformat(), "actor": r.actor, "action": r.action, "target": r.target,
                       "detail": r.detail} for r in rows]}


@router.get("/w/{ws_slug}/members")
def members(sc: Scope = Depends(scoped("audit.read"))) -> dict:
    rows = sc.db.execute(select(User.email, User.name, Membership.role).join(Membership, Membership.user_id == User.id)
                         .where(Membership.workspace_id == sc.ws.id).order_by(User.email)).all()
    return {"items": [{"email": e, "name": n, "role": r} for e, n, r in rows]}
