"""Carga inicial idempotente: workspaces, produtos, mercados, frentes e catálogo legado.

Estados iniciais das frentes Binary (prompt mestre, editáveis pelo diretor):
  principais: Fintech BR, Fintech UK, AI DE · exploratórias: Agro BR, AI UK, Fintech DE · demais: radar.
Nenhuma frente nasce com volume autorizado: ativar exige critérios de prontidão completos.
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from importlib import resources

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx.auth.core import audit, hash_password
from bx.db.models import CatalogItemRow, Front, IntegrationSetting, Market, Membership, Product, User, Workspace

BINARY_PRODUCTS = [("fintech", "Fintech OS"), ("agro", "Agro OS"), ("retail", "Retail OS"), ("ai", "AI OS")]
BINARY_MARKETS = [("br", "Brasil", "America/Sao_Paulo", ["pt-BR"]), ("gb", "Reino Unido", "Europe/London", ["en-GB"]),
                  ("de", "Alemanha", "Europe/Berlin", ["de-DE", "en-GB"])]
EXTRA_MARKETS = [("ie", "Irlanda", "Europe/Dublin", ["en-GB"])]
INITIAL_STATE = {("fintech", "br"): "principal", ("fintech", "gb"): "principal", ("ai", "de"): "principal",
                 ("agro", "br"): "exploratoria", ("ai", "gb"): "exploratoria", ("fintech", "de"): "exploratoria"}
NOTES = {("retail", "br"): "Priorizar parceiros/agências antes de escalar outbound.",
         ("retail", "gb"): "Priorizar parceiros/agências antes de escalar outbound.",
         ("retail", "de"): "Priorizar parceiros/agências antes de escalar outbound.",
         ("agro", "gb"): "CPR e tokenização não são mensagem de abertura padrão na Europa.",
         ("agro", "de"): "CPR e tokenização não são mensagem de abertura padrão na Europa."}
RETIRED = ["wati"]
INTEGRATIONS = ["chatwoot", "meta_whatsapp", "twenty", "instagram", "elevenlabs", "email", "anthropic", "polimata", "radar_ai", "social", "prospect", "scanner", "executor", "verticais"]


def _ws(db: Db, slug: str, name: str, demo: bool = False) -> Workspace:
    ws = db.scalar(select(Workspace).where(Workspace.slug == slug))
    if ws is None:
        ws = Workspace(slug=slug, name=name, is_demo=demo)
        db.add(ws)
        db.flush()
    return ws


def _portfolio(db: Db, ws: Workspace, products, markets, states=None, notes=None) -> None:
    states, notes = states or {}, notes or {}
    pmap, mmap = {}, {}
    for code, name in products:
        p = db.scalar(select(Product).where(Product.workspace_id == ws.id, Product.code == code))
        if p is None:
            p = Product(workspace_id=ws.id, code=code, name=name)
            db.add(p)
        pmap[code] = p
    for code, name, tz, langs in markets:
        m = db.scalar(select(Market).where(Market.workspace_id == ws.id, Market.code == code))
        if m is None:
            m = Market(workspace_id=ws.id, code=code, name=name, timezone=tz, languages=langs)
            db.add(m)
        mmap[code] = m
    db.flush()
    for pc, p in pmap.items():
        for mc, m in mmap.items():
            f =db.scalar(select(Front).where(Front.workspace_id == ws.id, Front.product_id == p.id, Front.market_id == m.id))
            if f is None:
                db.add(Front(workspace_id=ws.id, product_id=p.id, market_id=m.id, state=states.get((pc, mc), "radar"),
                             readiness={k: False for k in ("icp", "oferta", "fonte_contas", "base_legal_canal",
                                                           "conteudo_prova", "responsavel_humano", "capacidade",
                                                           "politica_aprovada", "metrica_negocio")},
                             note=notes.get((pc, mc))))
    for integ in INTEGRATIONS:
        if not db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id,
                                                         IntegrationSetting.integration == integ)):
            db.add(IntegrationSetting(workspace_id=ws.id, integration=integ, mode="off"))
    for velho in RETIRED:  # integrações desligadas de vez (Wati, dez/2026): some da lista e de qualquer modo
        row = db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id, IntegrationSetting.integration == velho))
        if row is not None:
            db.delete(row)


def load_catalog(db: Db, workspaces: dict[str, Workspace]) -> int:
    data = json.loads(resources.files("bx.catalog").joinpath("seed/legacy_catalog.json").read_text("utf-8"))
    n = 0
    for d in data:
        ws = workspaces[d["workspace"]]
        exists = db.scalar(select(CatalogItemRow.id).where(CatalogItemRow.workspace_id == ws.id,
                                                            CatalogItemRow.kind == d["kind"], CatalogItemRow.key == d["key"],
                                                            CatalogItemRow.version == 1))
        if exists:
            continue
        db.add(CatalogItemRow(workspace_id=ws.id, kind=d["kind"], key=d["key"], title=d["title"][:255],
                              status=d["status"], product=d.get("product"), market=d.get("market"),
                              channel=d.get("channel"), language=d.get("language"), content=d["content"],
                              source=d["source"], claims=d["claims"]))
        n += 1
    return n


def seed(db: Db) -> dict[str, Workspace]:
    binary = _ws(db, "binary", "Binary XZ")
    core = _ws(db, "core", "Core")
    _portfolio(db, binary, BINARY_PRODUCTS, BINARY_MARKETS, INITIAL_STATE, NOTES)
    _portfolio(db, core, [("core", "Core")], [("br", "Brasil", "America/Sao_Paulo", ["pt-BR"])], {("core", "br"): "principal"})
    for code, name, tz, langs in EXTRA_MARKETS:  # Irlanda: mercado cadastrado, sem frentes até decisão
        if not db.scalar(select(Market).where(Market.workspace_id == binary.id, Market.code == code)):
            db.add(Market(workspace_id=binary.id, code=code, name=name, timezone=tz, languages=langs))
    n = load_catalog(db, {"binary": binary, "core": core})
    from bx.radar.seed import seed_radar
    radar = seed_radar(db, binary)  # radar só no workspace Binary; a Core não recebe inteligência da Binary
    from bx.executor.service import semear
    executor = {"binary": semear(db, binary), "core": semear(db, core)}  # metas, plano v1 e aprendizados dos repositórios
    from bx.verticais.service import semear as semear_verticais
    executor["verticais"] = {"binary": semear_verticais(db, binary), "core": semear_verticais(db, core)}
    audit(db, "system", "seed", detail={"catalog_items_new": n, "radar": radar, "executor": executor})
    return {"binary": binary, "core": core}


def create_user(db: Db, email: str, name: str, password: str, memberships: dict[str, str], superadmin: bool = False) -> User:
    u = db.scalar(select(User).where(User.email == email.lower()))
    if u is None:
        u = User(email=email.lower(), name=name, password_hash=hash_password(password), is_superadmin=superadmin)
        db.add(u)
        db.flush()
    for slug, role in memberships.items():
        ws = db.scalar(select(Workspace).where(Workspace.slug == slug))
        if ws and not db.scalar(select(Membership).where(Membership.user_id == u.id, Membership.workspace_id == ws.id)):
            db.add(Membership(user_id=u.id, workspace_id=ws.id, role=role))
    audit(db, "system", "user.upsert", target=email.lower(), detail={"memberships": memberships, "superadmin": superadmin})
    return u


def seed_demo(db: Db, n_accounts: int = 24, rng_seed: int = 7) -> Workspace:
    """Workspace demo isolado, com dados sintéticos (nomes e números fictícios)."""
    from bx.ingest.normalize import ingest_chatwoot

    demo = _ws(db, "demo", "Demonstração (dados fictícios)", demo=True)
    _portfolio(db, demo, BINARY_PRODUCTS, BINARY_MARKETS, INITIAL_STATE, NOTES)
    rng = random.Random(rng_seed)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    convs = []
    for i in range(1, n_accounts + 1):
        msgs = []
        t = now - timedelta(days=rng.randint(0, 20), hours=rng.randint(0, 23))
        for j in range(rng.randint(1, 6)):
            incoming = j % 2 == 0
            msgs.append({"id": i * 100 + j, "message_type": 0 if incoming else 1,
                         "sender_type": "Contact" if incoming else rng.choice(["User", "AgentBot"]),
                         "content": f"Mensagem demo {j + 1}", "created_at": int((t + timedelta(minutes=17 * j)).timestamp())})
        convs.append({"id": 9000 + i, "status": rng.choice(["open", "resolved", "pending"]),
                      "labels": rng.sample(["fintech", "agro", "ai", "retail", "lead", "reuniao"], 2),
                      "meta": {"channel": "Channel::Whatsapp",
                               "sender": {"id": 7000 + i, "name": f"Pessoa Demo {i:02d}",
                                          "phone_number": f"+44770090{i:04d}",
                                          "additional_attributes": {"company_name": f"Empresa Demo {(i - 1) // 2 + 1:02d}"}}},
                      "messages": msgs})
    ingest_chatwoot(db, demo, convs)
    return demo
