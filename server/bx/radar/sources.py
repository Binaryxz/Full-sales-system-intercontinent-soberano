"""Coleta de notícias e Instagram dos concorrentes.

Notícias:
- GDELT DOC API (aberta, uso comercial permitido com atribuição; limite de 1 requisição a cada 5 s);
- feeds RSS setoriais (Finsiders, AgFeed…) lidos uma vez por ciclo e casados pelo nome do concorrente.
  Google News fica de fora: o robots.txt proíbe /rss. Bing News RSS também: os termos vetam uso comercial.
Instagram: Graph API, Business Discovery (dados públicos de contas Business/Creator), autenticada com o
token da Meta no cabeçalho — nunca na URL. Sem `BX_RADAR_IG_USER_ID` a fonte fica parada com motivo.
"""
from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx.db.models import Competitor, CompetitorItem, CompetitorSource
from bx.radar.collector import Fetcher
from bx.settings import get_settings

GDELT_MIN_INTERVAL = 5.5
GDELT_BACKOFF = 600.0
_last_gdelt = [0.0]
_gdelt_paused_until = [0.0]


def gdelt_url(name: str) -> str:
    s = get_settings()
    q = quote(f'"{name}"')
    return f"{s.radar_gdelt_url}?query={q}&mode=artlist&format=json&maxrecords=25&timespan=7d&sort=datedesc"


def ig_username(url_or_handle: str | None) -> str | None:
    if not url_or_handle:
        return None
    h = url_or_handle.strip()
    if h.startswith("http"):
        u = urlsplit(h)
        if (u.hostname or "").lower() not in ("instagram.com", "www.instagram.com"):
            return None
        parts = [p for p in u.path.split("/") if p]
        h = parts[0] if parts else ""
    h = h.lstrip("@")
    return h if re.fullmatch(r"[A-Za-z0-9._]{1,30}", h) and not set(h) <= {"."} else None


def _dt(v: str | None) -> datetime | None:
    if not v:
        return None
    for f in (lambda x: datetime.strptime(x, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc),
              lambda x: parsedate_to_datetime(x),
              lambda x: datetime.fromisoformat(x.replace("Z", "+00:00").replace("+0000", "+00:00"))):
        try:
            d = f(v)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except Exception:
            continue
    return None


def _store(db: Db, comp: Competitor, src: CompetitorSource | None, kind: str, ext: str, **kw) -> bool:
    if db.scalar(select(CompetitorItem.id).where(CompetitorItem.competitor_id == comp.id, CompetitorItem.kind == kind,
                                                 CompetitorItem.external_id == ext[:300])):
        return False
    db.add(CompetitorItem(workspace_id=comp.workspace_id, competitor_id=comp.id, source_id=src.id if src else None, kind=kind,
                          external_id=ext[:300], **kw))
    return True


def collect_gdelt(db: Db, src: CompetitorSource, fetcher: Fetcher, sleep=time.sleep) -> tuple[str, int]:
    if time.monotonic() < _gdelt_paused_until[0]:
        return "GDELT em pausa (limite)", 0
    wait = GDELT_MIN_INTERVAL - (time.monotonic() - _last_gdelt[0])
    if wait > 0:
        sleep(wait)
    _last_gdelt[0] = time.monotonic()
    r = fetcher.get(src.url)
    if r.status == 429:
        _gdelt_paused_until[0] = time.monotonic() + GDELT_BACKOFF  # respeita o limite: pausa o GDELT para todos
        return "GDELT em pausa (limite)", 0
    if r.error or r.text is None:
        return f"erro: {r.error}"[:40], 0
    try:
        arts = json.loads(r.text).get("articles", []) if r.text.strip().startswith("{") else []
    except ValueError:
        return "erro: resposta inválida", 0
    new = 0
    for a in arts:
        if a.get("url"):
            new += _store(db, src.competitor, src, "news", a["url"], title=(a.get("title") or "")[:1000], url=a["url"][:1000],
                          outlet=(a.get("domain") or "")[:200], published_at=_dt(a.get("seendate")),
                          metrics={"language": a.get("language"), "country": a.get("sourcecountry")})
    return ("sem notícias novas" if not new else f"{new} notícias"), new


def parse_rss(xml: str) -> list[dict]:
    try:
        root = ET.fromstring(xml.encode() if isinstance(xml, str) else xml)
    except ET.ParseError:
        return []
    out = []
    for it in root.iter("item"):
        g = lambda t: (it.findtext(t) or "").strip()
        out.append({"title": g("title"), "link": g("link"), "description": re.sub(r"<[^>]+>", " ", g("description")),
                    "date": g("pubDate"), "guid": g("guid") or g("link")})
    return out


def _name_pattern(name: str) -> re.Pattern | None:
    base = re.split(r"[(+]", name)[0].strip()
    if len(base) < 4:
        return None  # nomes curtos geram falso positivo demais (ex.: "Phi", "Lia")
    return re.compile(r"(?<![\w])" + re.escape(base) + r"(?![\w])", re.I)


def collect_sector_feeds(db: Db, comps: list[Competitor], fetcher: Fetcher) -> dict:
    s = get_settings()
    feeds = [f.strip() for f in s.radar_news_feeds.split(",") if f.strip()]
    pats = [(c, _name_pattern(c.name)) for c in comps]
    stats = {"feeds": 0, "items": 0, "errors": 0}
    for feed in feeds:
        r = fetcher.get(feed)
        if r.error or not r.text:
            stats["errors"] += 1
            continue
        stats["feeds"] += 1
        outlet = urlsplit(feed).hostname
        for it in parse_rss(r.text):
            hay = f"{it['title']} {it['description']}"
            for c, p in pats:
                if p and p.search(hay) and it["link"]:
                    stats["items"] += _store(db, c, None, "news", it["guid"] or it["link"], title=it["title"][:1000],
                                             url=it["link"][:1000], outlet=outlet, published_at=_dt(it["date"]),
                                             metrics={"via": "rss"})
    return stats


def collect_instagram(db: Db, src: CompetitorSource, fetcher: Fetcher) -> tuple[str, int]:
    s = get_settings()
    user = ig_username(src.url)
    if not user:
        return "perfil inválido", 0
    if not s.radar_ig_user_id:
        return "IG não configurado", 0
    fields = (f"business_discovery.username({user}){{username,followers_count,media_count,"
              f"media.limit(12){{id,caption,permalink,timestamp,like_count,comments_count,media_type}}}}")
    url = f"{s.graph_url}/{s.radar_ig_user_id}?fields={quote(fields, safe='(){},.')}"
    headers = {"Authorization": f"Bearer {s.meta_token.get_secret_value()}"} if s.meta_token else None
    r = fetcher.get(url, headers=headers)
    if r.error or not r.text:
        return f"erro: {r.error}"[:40], 0
    try:
        bd = json.loads(r.text).get("business_discovery") or {}
    except ValueError:
        return "erro: resposta inválida", 0
    if not bd:
        return "conta não é Business/Creator", 0
    comp = src.competitor
    new = 0
    for m in (bd.get("media") or {}).get("data", []):
        new += _store(db, comp, src, "instagram", m["id"], title=(m.get("caption") or "")[:1000], url=m.get("permalink"),
                      outlet="instagram", published_at=_dt(m.get("timestamp")),
                      metrics={"likes": m.get("like_count"), "comments": m.get("comments_count"), "type": m.get("media_type")})
    profile = {"followers": bd.get("followers_count"), "posts": bd.get("media_count"),
               "at": datetime.now(timezone.utc).isoformat()}
    # um retrato do perfil por hora: série de seguidores para comparar crescimento
    _store(db, comp, src, "ig_profile", f"{datetime.now(timezone.utc):%Y-%m-%dT%H}", title=None, url=None, outlet="instagram",
           published_at=datetime.now(timezone.utc), metrics=profile)
    return f"{new} posts novos", new
