"""Modelo canônico (fatia 1). Datas em UTC; tudo que é de negócio pertence a um workspace.

Isolamento Binary × Core: toda tabela de negócio tem `workspace_id` NOT NULL e as consultas da
API passam por `bx.api.deps.scoped` que exige o workspace da rota e a filiação do usuário.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (JSON, BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> uuid.UUID:
    return uuid.uuid4()


class Base(DeclarativeBase):
    pass


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)


def _ws() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("workspace.id", ondelete="RESTRICT"), nullable=False, index=True)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now())


# ---- identidade e acesso ------------------------------------------------------------------------
class Workspace(Base):
    __tablename__ = "workspace"
    id: Mapped[uuid.UUID] = _id()
    slug: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = _created()


class User(Base):
    __tablename__ = "app_user"
    id: Mapped[uuid.UUID] = _id()
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_superadmin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = _created()
    memberships: Mapped[list["Membership"]] = relationship(back_populates="user", lazy="selectin")


ROLES = ("admin", "director", "approver", "operator", "analyst", "data_steward", "viewer")


class Membership(Base):
    __tablename__ = "membership"
    __table_args__ = (UniqueConstraint("user_id", "workspace_id"),
                      CheckConstraint(f"role IN ({', '.join(repr(r) for r in ROLES)})", name="membership_role"))
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False)
    workspace_id: Mapped[uuid.UUID] = _ws()
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    user: Mapped[User] = relationship(back_populates="memberships")
    workspace: Mapped[Workspace] = relationship(lazy="joined")


class Session(Base):
    __tablename__ = "user_session"
    id: Mapped[uuid.UUID] = _id()
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip: Mapped[str | None] = mapped_column(String(64))


# ---- portfólio: produto × mercado = frente --------------------------------------------------------
class Product(Base):
    __tablename__ = "product"
    __table_args__ = (UniqueConstraint("workspace_id", "code"),)
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)


class Market(Base):
    __tablename__ = "market"
    __table_args__ = (UniqueConstraint("workspace_id", "code"),)
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    code: Mapped[str] = mapped_column(String(8), nullable=False)     # br, gb, de, ie
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    languages: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)


FRONT_STATES = ("radar", "principal", "exploratoria", "pausada", "bloqueada")
READINESS = ("icp", "oferta", "fonte_contas", "base_legal_canal", "conteudo_prova", "responsavel_humano",
             "capacidade", "politica_aprovada", "metrica_negocio")


class Front(Base):
    __tablename__ = "front"
    __table_args__ = (UniqueConstraint("workspace_id", "product_id", "market_id"),
                      CheckConstraint(f"state IN ({', '.join(repr(s) for s in FRONT_STATES)})", name="front_state"))
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("product.id"), nullable=False)
    market_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("market.id"), nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="radar")
    readiness: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)   # critério -> bool
    authorized_daily_volume: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    owner: Mapped[str | None] = mapped_column(String(120))
    next_decision: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    product: Mapped[Product] = relationship(lazy="joined")
    market: Mapped[Market] = relationship(lazy="joined")


# ---- contas, pessoas e identidades ----------------------------------------------------------------
class Account(Base):
    __tablename__ = "account"
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    domain: Mapped[str | None] = mapped_column(String(255))
    country: Mapped[str | None] = mapped_column(String(8))
    source: Mapped[str | None] = mapped_column(String(60))
    score: Mapped[float | None] = mapped_column()
    score_reasons: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    owner: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = _created()
    people: Mapped[list["Person"]] = relationship(back_populates="account")


class Person(Base):
    __tablename__ = "person"
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    account_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("account.id"), index=True)
    name: Mapped[str | None] = mapped_column(String(255))
    phone_e164: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(254))
    persona: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = _created()
    account: Mapped[Account | None] = relationship(back_populates="people")
    __table_args__ = (Index("ix_person_ws_phone", "workspace_id", "phone_e164"),
                      Index("ix_person_ws_email", "workspace_id", "email"))


class IdentityMapping(Base):
    """ID externo (Chatwoot contact 123, Wati wa_id, Twenty person uuid) -> entidade interna."""
    __tablename__ = "identity_mapping"
    __table_args__ = (UniqueConstraint("workspace_id", "system", "entity", "external_id"),)
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    system: Mapped[str] = mapped_column(String(30), nullable=False)      # chatwoot, wati, twenty, instagram
    entity: Mapped[str] = mapped_column(String(30), nullable=False)      # person, account, conversation
    external_id: Mapped[str] = mapped_column(String(120), nullable=False)
    internal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    created_at: Mapped[datetime] = _created()


class Conversation(Base):
    __tablename__ = "conversation"
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    person_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("person.id"), index=True)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    system: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str | None] = mapped_column(String(30))
    labels: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    human_takeover_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_outbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deep_link: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = _created()


class Message(Base):
    __tablename__ = "message"
    __table_args__ = (UniqueConstraint("workspace_id", "system", "external_id"),)
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    conversation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("conversation.id", ondelete="CASCADE"),
                                                       nullable=False, index=True)
    system: Mapped[str] = mapped_column(String(30), nullable=False)
    external_id: Mapped[str] = mapped_column(String(120), nullable=False)
    direction: Mapped[str] = mapped_column(String(10), nullable=False)          # in, out
    author_kind: Mapped[str] = mapped_column(String(10), nullable=False)        # contact, human, bot, system
    body: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str | None] = mapped_column(String(30))


# ---- consentimento e supressão ----------------------------------------------------------------------
class Consent(Base):
    __tablename__ = "consent"
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    person_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("person.id"), index=True)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    purpose: Mapped[str] = mapped_column(String(40), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)       # granted, revoked, expired
    text_version: Mapped[str | None] = mapped_column(String(60))
    source: Mapped[str] = mapped_column(String(60), nullable=False)
    evidence: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Suppression(Base):
    """Opt-out / não-ligar. Chave guardada como hash (sha256 da chave normalizada) + sufixo para leitura."""
    __tablename__ = "suppression"
    __table_args__ = (UniqueConstraint("workspace_id", "channel", "key_hash"),)
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    channel: Mapped[str] = mapped_column(String(20), nullable=False)      # "*" = todos os canais
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    key_hint: Mapped[str] = mapped_column(String(12), nullable=False)
    reason: Mapped[str] = mapped_column(String(60), nullable=False)
    source: Mapped[str] = mapped_column(String(60), nullable=False)
    created_at: Mapped[datetime] = _created()


# ---- controle de execução ----------------------------------------------------------------------------
class IntegrationSetting(Base):
    __tablename__ = "integration_setting"
    __table_args__ = (UniqueConstraint("workspace_id", "integration"),
                      CheckConstraint("mode IN ('off','dry_run','allowlist','shadow','canary','on')", name="integration_mode"))
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    integration: Mapped[str] = mapped_column(String(40), nullable=False)
    mode: Mapped[str] = mapped_column(String(12), nullable=False, default="off")
    secret_ref: Mapped[str | None] = mapped_column(String(120))     # nome do secret, nunca o valor
    config: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)


class KillSwitchRow(Base):
    __tablename__ = "kill_switch"
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    value: Mapped[str] = mapped_column(String(80), nullable=False)
    kinds: Mapped[list] = mapped_column(JSONType, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(String(254), nullable=False)
    created_at: Mapped[datetime] = _created()
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_by: Mapped[str | None] = mapped_column(String(254))


# ---- experimentos -------------------------------------------------------------------------------------
class Experiment(Base):
    __tablename__ = "experiment"
    __table_args__ = (UniqueConstraint("workspace_id", "key"),)
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    front_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("front.id"))
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    hypothesis: Mapped[str] = mapped_column(Text, nullable=False)
    variable: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False, default="person")
    primary_metric: Mapped[str] = mapped_column(String(60), nullable=False)
    n_target: Mapped[int] = mapped_column(Integer, nullable=False)
    decision_rule: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")   # draft, running, paused, closed
    result: Mapped[str | None] = mapped_column(Text)
    seed: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    algorithm: Mapped[str] = mapped_column(String(60), nullable=False)
    registered_at: Mapped[datetime] = _created()
    arms: Mapped[list["ExperimentArm"]] = relationship(lazy="selectin", order_by="ExperimentArm.position")


class ExperimentArm(Base):
    __tablename__ = "experiment_arm"
    __table_args__ = (UniqueConstraint("experiment_id", "arm_key"),)
    id: Mapped[uuid.UUID] = _id()
    experiment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("experiment.id", ondelete="CASCADE"), nullable=False)
    arm_key: Mapped[str] = mapped_column(String(80), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    is_control: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")
    weight: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    template_key: Mapped[str | None] = mapped_column(String(120))
    status_reason: Mapped[str | None] = mapped_column(Text)


class AssignmentRow(Base):
    __tablename__ = "assignment"
    __table_args__ = (UniqueConstraint("experiment_id", "unit_id"),)
    id: Mapped[uuid.UUID] = _id()
    experiment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("experiment.id", ondelete="CASCADE"), nullable=False)
    unit_id: Mapped[str] = mapped_column(String(120), nullable=False)
    arm_key: Mapped[str] = mapped_column(String(80), nullable=False)
    method: Mapped[str] = mapped_column(String(30), nullable=False)
    algorithm: Mapped[str] = mapped_column(String(60), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# ---- plays --------------------------------------------------------------------------------------------
class PlayRunRow(Base):
    __tablename__ = "play_run"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id: Mapped[uuid.UUID] = _ws()
    play: Mapped[str] = mapped_column(String(60), nullable=False)
    trigger: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    before: Mapped[dict | None] = mapped_column(JSONType)
    after: Mapped[dict | None] = mapped_column(JSONType)
    steps: Mapped[list["PlayStepRow"]] = relationship(lazy="selectin", order_by="PlayStepRow.position")


class PlayStepRow(Base):
    __tablename__ = "play_step"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("play_run.id", ondelete="CASCADE"), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    step: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    result: Mapped[str] = mapped_column(Text, nullable=False)
    log: Mapped[str | None] = mapped_column(Text)
    ms: Mapped[int] = mapped_column(Integer, nullable=False)
    effect: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


# ---- catálogo de modelos (templates, prompts, conhecimento) ----------------------------------------------
class CatalogItemRow(Base):
    __tablename__ = "catalog_item"
    __table_args__ = (UniqueConstraint("workspace_id", "kind", "key", "version"),)
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    key: Mapped[str] = mapped_column(String(160), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending_approval")
    product: Mapped[str | None] = mapped_column(String(40))
    market: Mapped[str | None] = mapped_column(String(8))
    channel: Mapped[str | None] = mapped_column(String(20))
    language: Mapped[str | None] = mapped_column(String(10))
    content: Mapped[dict | list | str] = mapped_column(JSONType, nullable=False)
    source: Mapped[dict] = mapped_column(JSONType, nullable=False)
    claims: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    approved_by: Mapped[str | None] = mapped_column(String(254))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()


# ---- auditoria (append-only: o papel da aplicação não tem UPDATE/DELETE nesta tabela) ----------------
class AuditEvent(Base):
    __tablename__ = "audit_event"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = _created()
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("workspace.id"), index=True)
    actor: Mapped[str] = mapped_column(String(254), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    target: Mapped[str | None] = mapped_column(String(200))
    detail: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    ip: Mapped[str | None] = mapped_column(String(64))


# ---- radar de concorrentes ------------------------------------------------------------------------
# Concorrentes "sugeridos" não são monitorados: só os "tracked" entram na coleta.
COMPETITOR_STATUS = ("suggested", "tracked", "archived")
SOURCE_KINDS = ("homepage", "pricing", "changelog", "blog", "docs", "careers", "reviews", "instagram", "news", "other")


class Competitor(Base):
    __tablename__ = "competitor"
    __table_args__ = (UniqueConstraint("workspace_id", "name"),
                      CheckConstraint("status IN ('suggested','tracked','archived')", name="competitor_status"))
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    website: Mapped[str | None] = mapped_column(String(500))
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    products: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)   # produtos Binary com que compete
    markets: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    country: Mapped[str | None] = mapped_column(String(200))
    instagram: Mapped[str | None] = mapped_column(String(300))
    priority: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    pricing: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)      # tabela de preços levantada pelo time
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="suggested")
    price_note: Mapped[str | None] = mapped_column(String(500))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    sources: Mapped[list["CompetitorSource"]] = relationship(back_populates="competitor", cascade="all, delete-orphan",
                                                             order_by="CompetitorSource.kind")


class CompetitorSource(Base):
    __tablename__ = "competitor_source"
    __table_args__ = (UniqueConstraint("competitor_id", "url"),)
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    competitor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("competitor.id", ondelete="CASCADE"),
                                                     nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(40))
    last_hash: Mapped[str | None] = mapped_column(String(64))
    last_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    competitor: Mapped[Competitor] = relationship(back_populates="sources")


class CompetitorSnapshot(Base):
    __tablename__ = "competitor_snapshot"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id: Mapped[uuid.UUID] = _ws()
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("competitor_source.id", ondelete="CASCADE"),
                                                 nullable=False, index=True)
    fetched_at: Mapped[datetime] = _created()
    http_status: Mapped[int | None] = mapped_column(Integer)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    text: Mapped[str | None] = mapped_column(Text)
    changed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    added: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    removed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    diff: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)        # resumo por IA da mudança (só texto público)
    error: Mapped[str | None] = mapped_column(String(500))


class Capability(Base):
    """Uma capacidade de mercado de um produto e o nosso nível nela (0 não tem … 3 referência; None = não avaliado)."""
    __tablename__ = "capability"
    __table_args__ = (UniqueConstraint("workspace_id", "key"),
                      CheckConstraint("our_level BETWEEN 0 AND 3", name="capability_level"))
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    key: Mapped[str] = mapped_column(String(40), nullable=False)
    product: Mapped[str] = mapped_column(String(20), nullable=False)
    area: Mapped[str] = mapped_column(String(40), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    weight: Mapped[int] = mapped_column(Integer, nullable=False, default=2)      # 1 baixa … 3 crítica para vender
    our_level: Mapped[int | None] = mapped_column(Integer)
    our_evidence: Mapped[str | None] = mapped_column(Text)


class CompetitorCapability(Base):
    __tablename__ = "competitor_capability"
    __table_args__ = (UniqueConstraint("competitor_id", "capability_key"),
                      CheckConstraint("level BETWEEN 0 AND 3", name="competitor_capability_level"))
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    competitor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("competitor.id", ondelete="CASCADE"),
                                                     nullable=False, index=True)
    capability_key: Mapped[str] = mapped_column(String(40), nullable=False)
    level: Mapped[int] = mapped_column(Integer, nullable=False)
    evidence: Mapped[str | None] = mapped_column(Text)
    evidence_url: Mapped[str | None] = mapped_column(String(1000))
    updated_at: Mapped[datetime] = _created()
    updated_by: Mapped[str | None] = mapped_column(String(254))


class CompetitorItem(Base):
    """Publicação coletada de um concorrente: notícia (GDELT/RSS setorial) ou post do Instagram."""
    __tablename__ = "competitor_item"
    __table_args__ = (UniqueConstraint("competitor_id", "kind", "external_id"),
                      Index("ix_competitor_item_ws_time", "workspace_id", "published_at"))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id: Mapped[uuid.UUID] = _ws()
    competitor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("competitor.id", ondelete="CASCADE"),
                                                     nullable=False, index=True)
    source_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("competitor_source.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(16), nullable=False)          # news | instagram
    external_id: Mapped[str] = mapped_column(String(300), nullable=False)
    title: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(String(1000))
    outlet: Mapped[str | None] = mapped_column(String(200))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metrics: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    fetched_at: Mapped[datetime] = _created()


class CompetitorAnalysis(Base):
    __tablename__ = "competitor_analysis"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id: Mapped[uuid.UUID] = _ws()
    competitor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("competitor.id", ondelete="CASCADE"),
                                                     nullable=False, index=True)
    created_at: Mapped[datetime] = _created()
    created_by: Mapped[str] = mapped_column(String(254), nullable=False)
    mode: Mapped[str] = mapped_column(String(12), nullable=False)          # off | dry_run | on
    comparison: Mapped[dict] = mapped_column(JSONType, nullable=False)     # comparação determinística (dados)
    narrative: Mapped[str | None] = mapped_column(Text)                    # texto da IA, só com base nos dados
    model: Mapped[str | None] = mapped_column(String(120))


class RadarRun(Base):
    __tablename__ = "radar_run"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = _created()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stats: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)


# ---- prospecção Brasil (base pública de CNPJ) ---------------------------------------------------------
PROSPECT_STAGES = ("filtrado", "validado", "enriquecido", "aprovado", "descartado")


class ProspectBatch(Base):
    """Lote importado: de onde veio (arquivos da Receita, CSV), parâmetros do filtro e contagens."""
    __tablename__ = "prospect_batch"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id: Mapped[uuid.UUID] = _ws()
    source: Mapped[str] = mapped_column(String(40), nullable=False)        # receita_arquivos | csv
    reference: Mapped[str | None] = mapped_column(String(300))             # período/arquivo de origem
    params: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    stats: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    created_by: Mapped[str] = mapped_column(String(254), nullable=False)
    created_at: Mapped[datetime] = _created()


class ProspectLead(Base):
    __tablename__ = "prospect_lead"
    __table_args__ = (UniqueConstraint("workspace_id", "cnpj"),
                      CheckConstraint("stage IN ('filtrado','validado','enriquecido','aprovado','descartado')",
                                      name="ck_prospect_stage"),
                      Index("ix_prospect_ws_stage", "workspace_id", "stage"))
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    batch_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("prospect_batch.id", ondelete="SET NULL"))
    cnpj: Mapped[str] = mapped_column(String(14), nullable=False)
    vertical: Mapped[str] = mapped_column(String(20), nullable=False, default="fintech", server_default="fintech")
    razao_social: Mapped[str] = mapped_column(String(255), nullable=False)
    nome_fantasia: Mapped[str | None] = mapped_column(String(255))
    uf: Mapped[str | None] = mapped_column(String(2))
    municipio: Mapped[str | None] = mapped_column(String(80))
    capital_social: Mapped[float | None] = mapped_column()
    inicio_atividade: Mapped[str | None] = mapped_column(String(10))
    cnae_principal: Mapped[str | None] = mapped_column(String(7))
    cnaes_alvo: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    match_cnae: Mapped[float] = mapped_column(nullable=False, default=0)
    motivo_match: Mapped[str] = mapped_column(String(20), nullable=False)
    palavra_chave: Mapped[str | None] = mapped_column(String(60))
    score: Mapped[float] = mapped_column(nullable=False, default=0)
    score_reasons: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    email: Mapped[str | None] = mapped_column(String(254))                 # e-mail corporativo declarado à Receita
    phones: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)   # [{bruto, status, tipo, e164}]
    phone_e164: Mapped[str | None] = mapped_column(String(20))             # melhor telefone da empresa
    decisor_nome: Mapped[str | None] = mapped_column(String(255))          # sem CPF: minimização (LGPD)
    decisor_qualificacao: Mapped[str | None] = mapped_column(String(40))
    decisor_admin: Mapped[bool | None] = mapped_column(Boolean)
    enrichment: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)  # site, telefone, linkedin, fontes...
    enriched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suppressed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # já chamamos? {chamado, certeza, canais:[{canal, quando, onde}], apollo:{...}} (sem telefone/e-mail em claro)
    historico: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    historico_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stage: Mapped[str] = mapped_column(String(12), nullable=False, default="filtrado")
    discard_reason: Mapped[str | None] = mapped_column(String(200))
    decided_by: Mapped[str | None] = mapped_column(String(254))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    account_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("account.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


# ---- scanner das operações (Chatwoot, Meta) ----------------------------------------------------------
class ScanSnapshot(Base):
    """Foto de uma varredura somente leitura. `summary` = agregados; `conversations` = histórico (dado pessoal)."""
    __tablename__ = "scan_snapshot"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id: Mapped[uuid.UUID] = _ws()
    source: Mapped[str] = mapped_column(String(200), nullable=False)
    window_days: Mapped[int] = mapped_column(Integer, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    summary: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    conversations: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    created_by: Mapped[str] = mapped_column(String(254), nullable=False)
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- executor (heartbeat, metas, planos, aprendizado)
PLAN_STATUS = ("proposto", "ativo", "rejeitado", "substituido")
RUN_STATUS = ("pulada", "simulada", "executada", "falhou", "aguardando_opus", "aguardando_legado")
ACTION_STATUS = ("rascunho", "aguardando_aprovacao", "aprovado", "em_envio", "enviado", "rejeitado", "falhou", "expirado")


class Goal(Base):
    """Meta configurável por atuação. `direcao`: min (atingir pelo menos) ou max (teto que não pode passar)."""
    __tablename__ = "exec_goal"
    __table_args__ = (UniqueConstraint("workspace_id", "atuacao", "metrica", "periodo"),
                      CheckConstraint("direcao in ('min','max')", name="ck_goal_direcao"),
                      CheckConstraint("periodo in ('dia','semana','mes')", name="ck_goal_periodo"))
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    atuacao: Mapped[str] = mapped_column(String(60), nullable=False)
    metrica: Mapped[str] = mapped_column(String(60), nullable=False)
    periodo: Mapped[str] = mapped_column(String(10), nullable=False, default="dia")
    alvo: Mapped[float] = mapped_column(nullable=False)
    unidade: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    direcao: Mapped[str] = mapped_column(String(3), nullable=False, default="min")
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    origem: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    nota: Mapped[str | None] = mapped_column(Text)
    updated_by: Mapped[str] = mapped_column(String(254), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    created_at: Mapped[datetime] = _created()


class ActuationPlan(Base):
    """Plano versionado de uma atuação: lista de tarefas (tipo, quantidade, agenda, executor, params)."""
    __tablename__ = "exec_plan"
    __table_args__ = (UniqueConstraint("workspace_id", "atuacao", "versao"),
                      CheckConstraint(f"status in {PLAN_STATUS}", name="ck_plan_status"),
                      Index("ix_exec_plan_ativo", "workspace_id", "atuacao", "status"))
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    atuacao: Mapped[str] = mapped_column(String(60), nullable=False)
    versao: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    tarefas: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    racional: Mapped[str] = mapped_column(Text, nullable=False, default="")
    autor: Mapped[str] = mapped_column(String(254), nullable=False)
    autor_tipo: Mapped[str] = mapped_column(String(10), nullable=False)  # seed | claude | humano
    decidido_por: Mapped[str | None] = mapped_column(String(254))
    decidido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    motivo_decisao: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class Learning(Base):
    """Banco de aprendizado por atuação: o que funcionou, o que é proibido, regras do dono, objeções."""
    __tablename__ = "exec_learning"
    __table_args__ = (UniqueConstraint("workspace_id", "atuacao", "chave"), Index("ix_exec_learning_at", "workspace_id", "atuacao", "status"))
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    atuacao: Mapped[str] = mapped_column(String(60), nullable=False)
    tipo: Mapped[str] = mapped_column(String(30), nullable=False)
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    evidencia: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    peso: Mapped[float] = mapped_column(nullable=False, default=1.0)
    fonte: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="ativo")
    chave: Mapped[str] = mapped_column(String(64), nullable=False)  # hash do texto normalizado (idempotência)
    created_by: Mapped[str] = mapped_column(String(254), nullable=False)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class TaskRun(Base):
    """Uma execução de tarefa num horário (slot). Único por slot: várias instâncias não duplicam."""
    __tablename__ = "exec_task_run"
    __table_args__ = (UniqueConstraint("workspace_id", "atuacao", "tarefa_id", "slot"),
                      CheckConstraint(f"status in {RUN_STATUS}", name="ck_run_status"),
                      Index("ix_exec_run_recent", "workspace_id", "started_at"))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id: Mapped[uuid.UUID] = _ws()
    atuacao: Mapped[str] = mapped_column(String(60), nullable=False)
    tarefa_id: Mapped[str] = mapped_column(String(60), nullable=False)
    tipo: Mapped[str] = mapped_column(String(40), nullable=False)
    plano_versao: Mapped[int] = mapped_column(Integer, nullable=False)
    slot: Mapped[str] = mapped_column(String(40), nullable=False)
    modo: Mapped[str] = mapped_column(String(12), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    resultado: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    erro: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExecAction(Base):
    """Outbox: o que o executor quer fazer fora da plataforma. Envio só aprovado e por quem tem a ferramenta."""
    __tablename__ = "exec_action"
    __table_args__ = (CheckConstraint(f"status in {ACTION_STATUS}", name="ck_action_status"),
                      CheckConstraint("risco in ('R0','R1','R2','R3','R4')", name="ck_action_risco"),
                      Index("ix_exec_action_q", "workspace_id", "status", "atuacao"))
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    atuacao: Mapped[str] = mapped_column(String(60), nullable=False)
    run_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("exec_task_run.id", ondelete="SET NULL"))
    tipo: Mapped[str] = mapped_column(String(30), nullable=False)
    risco: Mapped[str] = mapped_column(String(2), nullable=False)
    destino_ref: Mapped[str | None] = mapped_column(String(120))
    conteudo: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(22), nullable=False)
    decidido_por: Mapped[str | None] = mapped_column(String(254))
    decidido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    motivo: Mapped[str | None] = mapped_column(Text)
    resultado: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    expira_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class MetricReading(Base):
    """Valor medido de uma métrica num dia (vem do scanner, das execuções ou do agente legado)."""
    __tablename__ = "exec_metric"
    __table_args__ = (UniqueConstraint("workspace_id", "atuacao", "metrica", "dia", "fonte"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id: Mapped[uuid.UUID] = _ws()
    atuacao: Mapped[str] = mapped_column(String(60), nullable=False)
    metrica: Mapped[str] = mapped_column(String(60), nullable=False)
    dia: Mapped[str] = mapped_column(String(10), nullable=False)  # AAAA-MM-DD no fuso da atuação
    valor: Mapped[float] = mapped_column(nullable=False)
    fonte: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = _created()


class AgentToken(Base):
    """Credencial de máquina (sessão Claude, agente legado). Só o hash fica guardado; vale para um workspace."""
    __tablename__ = "agent_token"
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    nome: Mapped[str] = mapped_column(String(80), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    perms: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    created_by: Mapped[str] = mapped_column(String(254), nullable=False)
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExecutorBeat(Base):
    """Batimento de cada instância do executor."""
    __tablename__ = "exec_beat"
    instancia: Mapped[str] = mapped_column(String(80), primary_key=True)
    ultimo: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ticks: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    info: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)


# ------------------------------------------------------------------ verticais (cada uma no seu universo)
class Vertical(Base):
    """Uma vertical de negócio (Fintech OS, Agro OS…): produto, ICP, atuações do executor, caixas do Chatwoot,
    recorte do radar e marcas de conteúdo. Métricas, metas e aprendizados usam a chave `vertical:<code>`."""
    __tablename__ = "vertical"
    __table_args__ = (UniqueConstraint("workspace_id", "code"),)
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    nome: Mapped[str] = mapped_column(String(120), nullable=False)
    cor: Mapped[str] = mapped_column(String(20), nullable=False, default="mint")
    ordem: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    produto: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    icp: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    atuacoes: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    chatwoot: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)   # {conta, caixas[], etiquetas[]}
    radar_produto: Mapped[str | None] = mapped_column(String(40))
    marcas: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    paises: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)   # [{codigo, nome, idioma, fuso, moeda, atuacoes, caixas, sufixo, status}]
    updated_by: Mapped[str] = mapped_column(String(254), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    created_at: Mapped[datetime] = _created()


class VerticalRoutine(Base):
    """Rotina escrita (texto livre, versionado). Cada edição é uma versão nova; a anterior fica no histórico."""
    __tablename__ = "vertical_routine"
    __table_args__ = (UniqueConstraint("workspace_id", "vertical", "versao"),)
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    vertical: Mapped[str] = mapped_column(String(40), nullable=False)
    versao: Mapped[int] = mapped_column(Integer, nullable=False)
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    autor: Mapped[str] = mapped_column(String(254), nullable=False)
    motivo: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class MessageVersion(Base):
    """Uma versão de mensagem (abertura, follow-up…): o texto normalizado é a chave; `versao` segue a ordem de 1º uso."""
    __tablename__ = "msg_version"
    __table_args__ = (UniqueConstraint("workspace_id", "vertical", "etapa", "chave"),)
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    vertical: Mapped[str] = mapped_column(String(40), nullable=False)
    etapa: Mapped[str] = mapped_column(String(30), nullable=False, default="abertura")
    chave: Mapped[str] = mapped_column(String(64), nullable=False)
    versao: Mapped[int] = mapped_column(Integer, nullable=False)
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    origem: Mapped[str] = mapped_column(String(30), nullable=False, default="importacao")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ativa")   # ativa, teste, arquivada
    primeiro_uso: Mapped[str | None] = mapped_column(String(10))
    created_at: Mapped[datetime] = _created()


class MessageStat(Base):
    __tablename__ = "msg_stat"
    __table_args__ = (UniqueConstraint("version_id", "dia", "fonte"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id: Mapped[uuid.UUID] = _ws()
    version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("msg_version.id", ondelete="CASCADE"), nullable=False)
    dia: Mapped[str] = mapped_column(String(10), nullable=False)
    fonte: Mapped[str] = mapped_column(String(30), nullable=False, default="importacao")
    enviadas: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    respostas: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    positivas: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    conversoes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    optout: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ImportBatch(Base):
    __tablename__ = "import_batch"
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    vertical: Mapped[str] = mapped_column(String(40), nullable=False)
    arquivo: Mapped[str] = mapped_column(String(300), nullable=False)
    tipo: Mapped[str] = mapped_column(String(30), nullable=False)
    resumo: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    por: Mapped[str] = mapped_column(String(254), nullable=False)
    created_at: Mapped[datetime] = _created()


class VConversation(Base):
    """Conversa importada (histórico do dono). Telefone e e-mail mascarados no texto; contato só pelo nome exibido."""
    __tablename__ = "vertical_conversation"
    __table_args__ = (UniqueConstraint("workspace_id", "vertical", "chave"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id: Mapped[uuid.UUID] = _ws()
    vertical: Mapped[str] = mapped_column(String(40), nullable=False)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("import_batch.id", ondelete="SET NULL"))
    chave: Mapped[str] = mapped_column(String(64), nullable=False)
    canal: Mapped[str] = mapped_column(String(30), nullable=False, default="whatsapp")
    contato: Mapped[str | None] = mapped_column(String(160))
    inicio: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ultima: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    iniciada_por: Mapped[str] = mapped_column(String(10), nullable=False, default="nos")
    respondeu: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    positivo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    converteu: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    optout: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    abertura_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("msg_version.id", ondelete="SET NULL"))
    mensagens: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)


class AIAgentVersion(Base):
    """Uma IA que opera a vertical (SDR, follow-up, pautas, relatório, orquestradora…). Cada mudança de prompt/modelo
    é uma versão; a ativa é a de maior versão com status ativa."""
    __tablename__ = "ai_agent_version"
    __table_args__ = (UniqueConstraint("workspace_id", "vertical", "papel", "versao"),)
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    vertical: Mapped[str] = mapped_column(String(40), nullable=False)
    papel: Mapped[str] = mapped_column(String(40), nullable=False)
    nome: Mapped[str] = mapped_column(String(120), nullable=False)
    motor: Mapped[str] = mapped_column(String(20), nullable=False, default="abliterated")   # abliterated, polimata, opus
    modelo: Mapped[str] = mapped_column(String(80), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    versao: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ativa")
    autor: Mapped[str] = mapped_column(String(254), nullable=False)
    motivo: Mapped[str | None] = mapped_column(Text)
    remoto: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)   # preset/coleção/treino na Binary plat e Forja
    created_at: Mapped[datetime] = _created()


class Orchestration(Base):
    """Um pedido em linguagem natural à IA orquestradora e as ações que ela propôs (aplicadas só depois de validadas)."""
    __tablename__ = "orchestration"
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    vertical: Mapped[str] = mapped_column(String(40), nullable=False)
    alvo: Mapped[str] = mapped_column(String(20), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    resposta: Mapped[str | None] = mapped_column(Text)
    acoes: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="proposta")
    origem: Mapped[str] = mapped_column(String(20), nullable=False, default="humano")
    instrucao_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    por: Mapped[str] = mapped_column(String(254), nullable=False)
    created_at: Mapped[datetime] = _created()


class Instruction(Base):
    """O que o dono pediu (na sessão Claude Opus ou aqui). A orquestradora lê e transforma em mudança."""
    __tablename__ = "instruction"
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    vertical: Mapped[str | None] = mapped_column(String(40))
    origem: Mapped[str] = mapped_column(String(20), nullable=False, default="opus")
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pendente")   # pendente, processada, registrada, descartada
    orquestracao_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    por: Mapped[str] = mapped_column(String(254), nullable=False)
    created_at: Mapped[datetime] = _created()


class ScreeningCanal(Base):
    """Último screening de um canal no workspace: números agregados (sem contato), campanhas anteriores e achados."""
    __tablename__ = "screening_canal"
    __table_args__ = (UniqueConstraint("workspace_id", "canal", name="uq_screening_ws_canal"),)
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("workspace.id", ondelete="CASCADE"), nullable=False)
    canal: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    resumo: Mapped[str] = mapped_column(Text, nullable=False, default="")
    dados: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    coletado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ApiToken(Base):
    """Token de acesso por API, de um usuário num workspace. Só o hash fica guardado; o valor aparece uma vez.
    escopo 'leitura' = só GET do workspace; 'operar' = leitura + ferramentas da IA Geral (sem aprovar nada)."""
    __tablename__ = "api_token"
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False, index=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("workspace.id", ondelete="CASCADE"), nullable=False)
    nome: Mapped[str] = mapped_column(String(80), nullable=False)
    prefixo: Mapped[str] = mapped_column(String(16), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    escopo: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class IAGeralConversa(Base):
    """Conversa com a IA Geral (Opus): o histórico vai inteiro de volta à API a cada turno (blocos de raciocínio inclusos)."""
    __tablename__ = "ia_geral_conversa"
    id: Mapped[uuid.UUID] = _id()
    workspace_id: Mapped[uuid.UUID] = _ws()
    usuario: Mapped[str] = mapped_column(String(254), nullable=False)
    titulo: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    mensagens: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    acoes: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    artefatos: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)   # gráficos e aprovações, por turno
    anexos: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)      # metadados (+ pacote JSON, se for um)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
