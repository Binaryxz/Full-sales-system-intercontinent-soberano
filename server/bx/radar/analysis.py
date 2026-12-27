"""Análise comparativa concorrente × Binary XZ.

1. Comparação determinística (sempre): produto (capacidades), preço, mercados, presença digital
   (Instagram), mídia (notícias) e ritmo de mudança do site — só com dados coletados ou registrados.
   Onde falta dado, diz "sem dado"; nunca inventa vantagem.
2. Narrativa por IA (integração `radar_ai`): recebe só a comparação + trecho público do site e
   escreve leitura executiva; instruída a citar apenas os dados recebidos.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session as Db

from bx.db.models import (Capability, Competitor, CompetitorCapability, CompetitorItem, CompetitorSnapshot, CompetitorSource,
                          Front, Market, Workspace)

LOWER_IS_BETTER = {"setup_brl", "mensalidade_brl", "taxa_pix", "taxa_boleto", "ted", "taxa_cartao", "cartao", "abertura_pf",
                   "abertura_pj", "conta_ativa", "escrow", "pagamento_contas", "caas"}


def self_entity(db: Db, ws: Workspace) -> Competitor | None:
    return db.scalar(select(Competitor).where(Competitor.workspace_id == ws.id, Competitor.category == "self"))


def _num(v) -> float | None:
    try:
        return float(str(v).replace("%", "").replace(",", ".").split("-")[0].strip())
    except (TypeError, ValueError):
        return None


def _digital(db: Db, c: Competitor | None, since: datetime) -> dict:
    if c is None:
        return {}
    prof = db.scalar(select(CompetitorItem).where(CompetitorItem.competitor_id == c.id, CompetitorItem.kind == "ig_profile")
                     .order_by(CompetitorItem.id.desc()).limit(1))
    posts = list(db.scalars(select(CompetitorItem).where(CompetitorItem.competitor_id == c.id, CompetitorItem.kind == "instagram",
                                                         CompetitorItem.published_at >= since)))
    eng = [(p.metrics.get("likes") or 0) + (p.metrics.get("comments") or 0) for p in posts]
    news = db.scalar(select(func.count()).select_from(CompetitorItem).where(
        CompetitorItem.competitor_id == c.id, CompetitorItem.kind == "news", CompetitorItem.fetched_at >= since)) or 0
    changes = db.scalar(select(func.count()).select_from(CompetitorSnapshot).join(CompetitorSource).where(
        CompetitorSource.competitor_id == c.id, CompetitorSnapshot.changed.is_(True), CompetitorSnapshot.fetched_at >= since)) or 0
    return {"ig_followers": prof.metrics.get("followers") if prof else None, "ig_posts_30d": len(posts) if prof else None,
            "ig_avg_engagement": round(sum(eng) / len(eng), 1) if eng else None, "news_30d": news, "site_changes_30d": changes}


def _verdict(ours, theirs, lower_better=False) -> str:
    if ours is None or theirs is None:
        return "sem dado"
    if ours == theirs:
        return "empate"
    better = ours < theirs if lower_better else ours > theirs
    return "Binary melhor" if better else "Binary pior"


def compare(db: Db, ws: Workspace, comp: Competitor) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=30)
    me = self_entity(db, ws)
    caps = list(db.scalars(select(Capability).where(Capability.workspace_id == ws.id,
                                                    Capability.product.in_(comp.products or ["_"]))))
    theirs = {r.capability_key: r for r in db.scalars(select(CompetitorCapability).where(
        CompetitorCapability.competitor_id == comp.id))}
    product = []
    for c in sorted(caps, key=lambda c: (c.product, -c.weight, c.key)):
        t = theirs.get(c.key)
        product.append({"product": c.product, "key": c.key, "label": c.label, "weight": c.weight, "binary": c.our_level,
                        "competitor": t.level if t else None, "evidence": t.evidence if t else None,
                        "verdict": _verdict(c.our_level, t.level if t else None)})
    my_price = (me.pricing if me else {}) or {}
    price = [{"item": k, "binary": my_price.get(k), "competitor": v,
              "verdict": _verdict(_num(my_price.get(k)), _num(v), lower_better=k in LOWER_IS_BETTER)}
             for k, v in (comp.pricing or {}).items()]
    fronts = db.execute(select(Market.code).join(Front, Front.market_id == Market.id).where(
        Front.workspace_id == ws.id, Front.state.in_(("principal", "exploratoria")))).scalars().all()
    ours_m, theirs_m = set(fronts), set(comp.markets or [])
    markets = {"binary_active": sorted(ours_m), "competitor": sorted(theirs_m), "overlap": sorted(ours_m & theirs_m),
               "only_competitor": sorted(theirs_m - ours_m - {"global"})}
    d_me, d_them = _digital(db, me, since), _digital(db, comp, since)
    digital = [{"metric": k, "binary": d_me.get(k), "competitor": d_them.get(k), "verdict": _verdict(d_me.get(k), d_them.get(k))}
               for k in ("ig_followers", "ig_posts_30d", "ig_avg_engagement", "news_30d", "site_changes_30d")]
    recent = [{"kind": i.kind, "title": (i.title or "")[:200], "url": i.url, "outlet": i.outlet,
               "at": i.published_at.isoformat() if i.published_at else None}
              for i in db.scalars(select(CompetitorItem).where(CompetitorItem.competitor_id == comp.id,
                                                               CompetitorItem.kind.in_(("news", "instagram")))
                                  .order_by(CompetitorItem.published_at.desc().nulls_last()).limit(8))]
    rows = product + price + digital
    tally = {v: sum(1 for r in rows if r["verdict"] == v) for v in ("Binary pior", "Binary melhor", "empate", "sem dado")}
    return {"competitor": comp.name, "products": comp.products, "generated_at": datetime.now(timezone.utc).isoformat(),
            "tally": tally, "product": product, "pricing": price, "markets": markets, "digital": digital, "recent": recent,
            "price_note": comp.price_note}


PROMPT = """Você é analista sênior de inteligência competitiva da Binary XZ. Abaixo há uma comparação estruturada
entre a Binary XZ e o concorrente, mais um trecho público do site dele. Escreva em português, objetivo, com estas seções:
1. Resumo (2 linhas)
2. Onde a Binary está pior (só itens com veredito "Binary pior" ou evidência clara; diga o impacto na venda)
3. Onde a Binary está melhor
4. Lacunas de informação (itens "sem dado" que mais importam e como levantar)
5. Movimentos recentes (notícias, Instagram, site) e o que sinalizam
6. Três ações recomendadas para o time comercial e de produto
Use SOMENTE os dados fornecidos. Se algo não está nos dados, escreva "sem dado". Não invente números."""


def narrative_input(db: Db, comp: Competitor, comparison: dict) -> str:
    snap = db.scalar(select(CompetitorSnapshot).join(CompetitorSource).where(
        CompetitorSource.competitor_id == comp.id, CompetitorSnapshot.text.is_not(None))
        .order_by(CompetitorSnapshot.id.desc()).limit(1))
    site = (snap.text[:3000] if snap else "sem dado")
    return json.dumps(comparison, ensure_ascii=False)[:14000] + "\n\nTrecho do site:\n" + site
