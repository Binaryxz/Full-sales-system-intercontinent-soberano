"""Screening de todos os canais, só leitura: o que já rodou, como foi e o que está ligado.

Canais: Chatwoot (caixas, conversas e cada abertura de disparo, via o scanner), WhatsApp Cloud (números,
qualidade, modelos e envios/entregas por mês), anúncios da Meta, WATI, e-mail (Brevo), agenda (Calendly) e CRM
(Twenty). Cada canal sem chave vira "sem_chave"; erro de um canal não derruba os outros.

Nada de contato: só contagens, taxas, nomes de campanha/modelo e achados. Nenhum envio, nenhuma escrita fora.
As campanhas anteriores ganham a vertical pelo nome (fintech, agro, retail, ai, core) para aparecer em cada vertical.
"""
from __future__ import annotations

import os
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Callable

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx import cofre
from bx.db.models import ScreeningCanal, Workspace

CANAIS = ("chatwoot", "whatsapp_cloud", "meta_ads", "wati", "email_brevo", "agenda_calendly", "crm_twenty")
VERTICAIS = {"fintech": ("fintech", "pix", "bank", "baas", "pagamento", "payment", "fin-"), "agro": ("agro",),
             "retail": ("retail", "varejo", "loja", "shop"), "ai": ("ai os", "ai-os", "aios", "agente", "agent"),
             "core": ("core",)}
_lock = threading.Lock()
_http_factory: Callable[[], httpx.Client] | None = None   # testes substituem


def vertical_do_nome(nome: str | None) -> str | None:
    n = (nome or "").lower()
    for v, chaves in VERTICAIS.items():
        if any(k in n for k in chaves):
            return v
    return None


def _http() -> httpx.Client:
    if _http_factory:
        return _http_factory()
    return httpx.Client(timeout=40, verify=os.environ.get("SSL_CERT_FILE") or True)


def _guardar(db: Db, ws: Workspace, canal: str, status: str, resumo: str, dados: dict) -> None:
    r = db.scalar(select(ScreeningCanal).where(ScreeningCanal.workspace_id == ws.id, ScreeningCanal.canal == canal))
    if r is None:
        r = ScreeningCanal(workspace_id=ws.id, canal=canal)
        db.add(r)
    r.status, r.resumo, r.dados, r.coletado_em = status, resumo[:1000], dados, datetime.now(timezone.utc)


def _pct(a: float, b: float) -> float | None:
    return round(a / b, 4) if b else None


# ------------------------------------------------------------------ Chatwoot (reaproveita o scanner)
def _resumo_cw(part: dict, n_conv: int, dias: int) -> dict:
    aberturas = []
    for o in part.get("openings", [])[:60]:
        aberturas.append({"caixa": o.get("inbox"), "abertura": (o.get("exemplo") or o.get("abertura") or "")[:160],
                          "vertical": vertical_do_nome(f"{o.get('inbox')} {o.get('exemplo')}"),
                          "enviadas": o.get("enviadas"), "taxa_leitura": o.get("taxa_leitura"),
                          "taxa_resposta": o.get("taxa_resposta"), "taxa_positiva": o.get("taxa_positiva"),
                          "taxa_optout": o.get("taxa_optout"), "taxa_falha": o.get("taxa_falha")})
    caixas: dict[str, int] = defaultdict(int)
    for i in part.get("inboxes", []):
        caixas[i.get("channel") or "?"] += 1
    return {"janela_dias": dias, "contas": [{"nome": a.get("name"), "conversas": a.get("total"), "abertas": a.get("open"),
                                             "sem_dono": a.get("unassigned")} for a in part.get("accounts", [])],
            "caixas": dict(caixas), "conversas_na_janela": n_conv, "campanhas": aberturas,
            "achados": [f.get("texto") or f.get("title") or str(f)[:200] for f in part.get("findings", [])][:20],
            "wabas": sorted({i["waba_id"] for i in part.get("inboxes", []) if i.get("waba_id")}),
            "numeros": [{k: n.get(k) for k in ("inbox", "verified_name", "quality_rating", "messaging_limit_tier", "status", "erro")}
                        for n in part.get("meta_numbers", [])],
            "modelos": [{k: t.get(k) for k in ("name", "category", "status", "language", "quality")} for t in part.get("meta_templates", [])]}


def _chatwoot(db: Db, actor: str, dias: int, frescor_h: int = 20) -> dict[str, dict]:
    """Usa a varredura do scanner de menos de `frescor_h` horas; se faltar, roda uma nova (todas as contas, com
    limite por conta) e grava o snapshot de cada workspace. Devolve o resumo por workspace."""
    from bx.api.scanner import _gravar
    from bx.db.models import ScanSnapshot
    from bx.scanner import store
    from bx.scanner.chatwoot import meta_graph, scan
    from bx.settings import get_settings
    s = get_settings()
    slugs = set(store.account_map(s.chatwoot_accounts).values())
    limite = datetime.now(timezone.utc) - timedelta(hours=frescor_h)

    def recentes() -> dict[str, ScanSnapshot]:
        out = {}
        for slug in slugs:
            ws = db.scalar(select(Workspace).where(Workspace.slug == slug))
            row = ws and db.scalar(select(ScanSnapshot).where(ScanSnapshot.workspace_id == ws.id)
                                   .order_by(ScanSnapshot.generated_at.desc()).limit(1))
            if row is not None and row.generated_at >= limite:
                out[slug] = row
        return out
    snaps = recentes()
    if set(snaps) != slugs:
        tok = cofre.chatwoot_token()
        if not tok:
            return {}
        mt = s.meta_token.get_secret_value() if s.meta_token else cofre.get("meta_token")
        snap = scan(s.chatwoot_url, tok, days=dias, max_conv_per_account=2500, meta=meta_graph(mt) if mt else None,
                    log=lambda m: None)
        _gravar(db, snap, actor)
        db.commit()
        snaps = recentes()
    return {slug: _resumo_cw(r.summary or {}, len(r.conversations or []), r.window_days) for slug, r in snaps.items()}


# ------------------------------------------------------------------ WhatsApp Cloud (envios por mês)
def _whatsapp(http: httpx.Client, token: str, wabas: list[str], meses: int = 12) -> dict:
    G = "https://graph.facebook.com/v21.0"
    H = {"Authorization": f"Bearer {token}"}
    contas = []
    for w in wabas:
        info = http.get(f"{G}/{w}", params={"fields": "name,currency"}, headers=H).json()
        if "error" in info:
            contas.append({"waba": w, "erro": info["error"].get("message", "")[:160]})
            continue
        fim = int(time.time()) // 86400 * 86400
        pontos = []
        for k in range(max(1, meses // 3)):
            e, s = fim - k * 90 * 86400, fim - (k + 1) * 90 * 86400
            d = http.get(f"{G}/{w}", params={"fields": f"analytics.start({s}).end({e}).granularity(MONTH)"}, headers=H).json()
            pontos += (d.get("analytics") or {}).get("data_points") or []
        unicos: dict[tuple, dict] = {}
        for p in pontos:   # janelas vizinhas podem devolver o mesmo mês: fica o maior
            k = (p.get("start"), p.get("end"))
            if k not in unicos or int(p.get("sent") or 0) > int(unicos[k].get("sent") or 0):
                unicos[k] = p
        por_mes: dict[str, dict] = {}
        for p in unicos.values():
            m = datetime.fromtimestamp(p["start"], timezone.utc).strftime("%Y-%m")
            x = por_mes.setdefault(m, {"mes": m, "enviadas": 0, "entregues": 0})
            x["enviadas"] += int(p.get("sent") or 0)
            x["entregues"] += int(p.get("delivered") or 0)
        serie = sorted(por_mes.values(), key=lambda x: x["mes"])
        for x in serie:
            x["taxa_entrega"] = _pct(x["entregues"], x["enviadas"])
        tpl = http.get(f"{G}/{w}/message_templates", params={"fields": "name,status,category,language", "limit": 250}, headers=H).json()
        modelos = [{"nome": t.get("name"), "status": t.get("status"), "categoria": t.get("category"), "idioma": t.get("language"),
                    "vertical": vertical_do_nome(t.get("name"))} for t in tpl.get("data", [])]
        nums = http.get(f"{G}/{w}/phone_numbers", params={"fields": "verified_name,quality_rating,messaging_limit_tier,status"}, headers=H).json()
        contas.append({"waba": w, "nome": info.get("name"), "por_mes": serie,
                       "enviadas_12m": sum(x["enviadas"] for x in serie), "entregues_12m": sum(x["entregues"] for x in serie),
                       "numeros": [{k: n.get(k) for k in ("verified_name", "quality_rating", "messaging_limit_tier", "status")}
                                   for n in nums.get("data", [])],
                       "modelos": modelos})
    return {"contas": contas}


# ------------------------------------------------------------------ anúncios da Meta
def _meta_ads(http: httpx.Client, token: str, conta: str | None) -> tuple[str, dict]:
    G = "https://graph.facebook.com/v21.0"
    H = {"Authorization": f"Bearer {token}"}
    contas = [conta] if conta else []
    if not contas:
        d = http.get(f"{G}/me/adaccounts", params={"fields": "account_id", "limit": 50}, headers=H).json()
        if "error" in d:
            return "sem_permissao", {"erro": "o token da Meta não tem ads_read (é de WhatsApp). Ponha um token com ads_read "
                                             "e a conta de anúncios no cofre.", "detalhe": d["error"].get("message", "")[:160]}
        contas = [a["account_id"] for a in d.get("data", [])]
    campanhas = []
    for c in contas:
        c = c if str(c).startswith("act_") else f"act_{c}"
        d = http.get(f"{G}/{c}/insights", params={"level": "campaign", "date_preset": "maximum", "limit": 500,
                                                  "fields": "campaign_name,objective,spend,impressions,clicks,ctr,cpc,actions,date_start,date_stop",
                                                  "time_increment": "all_days"}, headers=H).json()
        if "error" in d:
            return "sem_permissao", {"erro": d["error"].get("message", "")[:200]}
        for x in d.get("data", []):
            acoes = {a["action_type"]: float(a.get("value") or 0) for a in x.get("actions") or []}
            leads = acoes.get("lead") or acoes.get("onsite_conversion.lead_grouped") or acoes.get("onsite_conversion.messaging_conversation_started_7d") or 0
            gasto = float(x.get("spend") or 0)
            campanhas.append({"nome": x.get("campaign_name"), "objetivo": x.get("objective"), "vertical": vertical_do_nome(x.get("campaign_name")),
                              "de": x.get("date_start"), "ate": x.get("date_stop"), "gasto": gasto, "impressoes": int(x.get("impressions") or 0),
                              "cliques": int(x.get("clicks") or 0), "ctr": float(x.get("ctr") or 0), "leads": leads,
                              "custo_por_lead": round(gasto / leads, 2) if leads else None})
    campanhas.sort(key=lambda x: -x["gasto"])
    return "ok", {"campanhas": campanhas[:300]}


# ------------------------------------------------------------------ WATI, Brevo, Calendly, Twenty
def _wati(http: httpx.Client) -> tuple[str, dict]:
    base, tok = cofre.get("wati_url"), cofre.get("wati_token")
    if not (base and tok):
        return "sem_chave", {}
    base = (base if base.startswith("http") else "https://" + base).rstrip("/")
    if len(base.split("/")) < 4:
        return "erro", {"erro": "a URL do WATI precisa do número do tenant (ex.: https://live-mt-server.wati.io/123456)"}
    H = {"Authorization": "Bearer " + tok.removeprefix("Bearer ")}
    t = http.get(base + "/api/v1/getMessageTemplates", params={"pageSize": 200}, headers=H)
    if t.status_code != 200:
        return "erro", {"erro": f"WATI HTTP {t.status_code}"}
    tj = t.json()
    modelos = [{"nome": m.get("elementName") or m.get("name"), "status": m.get("status"), "categoria": m.get("category"),
                "vertical": vertical_do_nome(m.get("elementName"))} for m in tj.get("messageTemplates") or []]
    c = http.get(base + "/api/v1/getContacts", params={"pageSize": 1}, headers=H)
    total = ((c.json().get("link") or {}).get("total") if c.status_code == 200 else None)
    return "ok", {"modelos": modelos, "contatos": total}


def _brevo(http: httpx.Client) -> tuple[str, dict]:
    k = cofre.get("brevo_key")
    if not k:
        return "sem_chave", {}
    camp, off = [], 0
    while off < 500:
        r = http.get("https://api.brevo.com/v3/emailCampaigns", params={"limit": 100, "offset": off, "statistics": "globalStats"},
                     headers={"api-key": k})
        if r.status_code != 200:
            return "erro", {"erro": f"Brevo HTTP {r.status_code}"}
        lote = r.json().get("campaigns") or []
        for c in lote:
            g = ((c.get("statistics") or {}).get("globalStats")) or {}
            env = int(g.get("sent") or 0)
            camp.append({"nome": c.get("name"), "enviada_em": c.get("sentDate"), "status": c.get("status"),
                         "vertical": vertical_do_nome(c.get("name")), "enviadas": env, "entregues": int(g.get("delivered") or 0),
                         "taxa_abertura": _pct(int(g.get("uniqueViews") or g.get("viewed") or 0), env),
                         "taxa_clique": _pct(int(g.get("uniqueClicks") or 0), env),
                         "taxa_descadastro": _pct(int(g.get("unsubscriptions") or 0), env),
                         "taxa_bounce": _pct(int(g.get("hardBounces") or 0) + int(g.get("softBounces") or 0), env)})
        if len(lote) < 100:
            break
        off += 100
    return "ok", {"campanhas": camp}


def _calendly(http: httpx.Client) -> tuple[str, dict]:
    k = cofre.get("calendly_token")
    if not k:
        return "sem_chave", {}
    H = {"Authorization": f"Bearer {k}"}
    me = http.get("https://api.calendly.com/users/me", headers=H)
    if me.status_code != 200:
        return "erro", {"erro": f"Calendly HTTP {me.status_code}"}
    org = me.json()["resource"]["current_organization"]
    desde = (datetime.now(timezone.utc) - timedelta(days=365)).isoformat()
    por_mes: dict[str, dict] = defaultdict(lambda: {"marcadas": 0, "canceladas": 0})
    url, params, n = "https://api.calendly.com/scheduled_events", {"organization": org, "min_start_time": desde, "count": 100}, 0
    while url and n < 20:
        d = http.get(url, params=params, headers=H).json()
        for e in d.get("collection") or []:
            m = (e.get("start_time") or "")[:7]
            por_mes[m]["canceladas" if e.get("status") == "canceled" else "marcadas"] += 1
        url, params, n = (d.get("pagination") or {}).get("next_page"), None, n + 1
    return "ok", {"por_mes": [{"mes": m, **v} for m, v in sorted(por_mes.items())]}


def _twenty(http: httpx.Client) -> tuple[str, dict]:
    base, k = cofre.get("twenty_url"), cofre.get("twenty_key")
    if not (base and k):
        return "sem_chave", {}
    base = (base if base.startswith("http") else "https://" + base).rstrip("/")
    r = http.get(base + "/rest/opportunities", params={"limit": 60}, headers={"Authorization": f"Bearer {k}"})
    if r.status_code != 200:
        return "erro", {"erro": f"Twenty HTTP {r.status_code}"}
    ops = ((r.json().get("data") or {}).get("opportunities")) or []
    etapas: dict[str, int] = defaultdict(int)
    for o in ops:
        etapas[str(o.get("stage") or "?")] += 1
    return "ok", {"oportunidades_amostra": len(ops), "por_etapa": dict(etapas)}


# ------------------------------------------------------------------ orquestração
def _resumo(canal: str, d: dict) -> str:
    if canal == "chatwoot":
        c = d.get("campanhas") or []
        return f"{sum(x.get('conversas') or 0 for x in d.get('contas', []))} conversas, {len(c)} aberturas de disparo medidas"
    if canal == "whatsapp_cloud":
        return " · ".join(f"{x.get('nome') or x['waba']}: {x.get('enviadas_12m', 0)} enviadas em 12 meses, {len(x.get('modelos', []))} modelos"
                          for x in d.get("contas", [])) or "nenhuma conta"
    if canal in ("meta_ads", "email_brevo"):
        c = d.get("campanhas") or []
        return f"{len(c)} campanhas" + (f", {sum(x.get('gasto', 0) for x in c):.0f} investidos" if canal == "meta_ads" else "")
    if canal == "wati":
        return f"{len(d.get('modelos') or [])} modelos, {d.get('contatos')} contatos"
    if canal == "agenda_calendly":
        return f"{sum(x['marcadas'] for x in d.get('por_mes', []))} reuniões em 12 meses"
    if canal == "crm_twenty":
        return f"{d.get('oportunidades_amostra')} oportunidades (amostra)"
    return ""


def rodar(db: Db, actor: str = "sistema:screening", dias: int = 90, so: str | None = None) -> dict[str, dict[str, str]]:
    """Screening completo. Canais da conta comercial (Meta, WATI, Brevo, Calendly, Twenty) vão para o workspace
    `screening_workspace`; Chatwoot e WhatsApp seguem o mapa de contas (o Core fica com o que é dele)."""
    from bx.settings import get_settings
    if not _lock.acquire(blocking=False):
        raise RuntimeError("já existe um screening em andamento")
    try:
        s = get_settings()
        wss = {w.slug: w for w in db.scalars(select(Workspace))}
        principal = wss.get(s.screening_workspace) or next(iter(wss.values()))
        res: dict[str, dict[str, str]] = defaultdict(dict)
        http = _http()
        mt = s.meta_token.get_secret_value() if s.meta_token else cofre.get("meta_token")

        def faz(ws: Workspace, canal: str, f):
            if so and canal != so:
                return
            try:
                st, d = f()
            except Exception as e:   # um canal com erro não derruba os outros
                db.rollback()
                st, d = "erro", {"erro": f"{type(e).__name__}: {str(e)[:200]}"}
            txt = _resumo(canal, d) if st == "ok" else (d.get("erro") or {"sem_chave": "falta a chave deste canal no cofre"}.get(st, st))
            _guardar(db, ws, canal, st, txt, d)
            db.commit()
            res[ws.slug][canal] = st

        # 1) canais rápidos da conta comercial
        waba_cofre = cofre.get("meta_waba_id")
        faz(principal, "whatsapp_cloud", lambda: ("ok", _whatsapp(http, mt, [waba_cofre])) if (mt and waba_cofre) else ("sem_chave", {}))
        faz(principal, "meta_ads", lambda: _meta_ads(http, mt, cofre.get("meta_ad_account")) if mt else ("sem_chave", {}))
        faz(principal, "wati", lambda: _wati(http))
        faz(principal, "email_brevo", lambda: _brevo(http))
        faz(principal, "agenda_calendly", lambda: _calendly(http))
        faz(principal, "crm_twenty", lambda: _twenty(http))
        # 2) Chatwoot (lento) e as WABAs que ele revela em cada workspace
        if not so or so in ("chatwoot", "whatsapp_cloud"):
            try:
                cw = _chatwoot(db, actor, dias)
            except Exception as e:
                db.rollback()
                cw = {"_erro": {"erro": f"{type(e).__name__}: {str(e)[:200]}"}}
            for slug, ws in wss.items():
                if "_erro" in cw:
                    faz(ws, "chatwoot", lambda: ("erro", cw["_erro"]))
                elif slug in cw:
                    faz(ws, "chatwoot", lambda slug=slug: ("ok", cw[slug]))
                elif not cofre.chatwoot_token():
                    faz(ws, "chatwoot", lambda: ("sem_chave", {}))
                wabas = list((cw.get(slug) or {}).get("wabas") or [])
                if ws.id == principal.id and waba_cofre and waba_cofre not in wabas:
                    wabas.append(waba_cofre)
                if wabas and mt:
                    faz(ws, "whatsapp_cloud", lambda w=wabas: ("ok", _whatsapp(http, mt, w)))
        return dict(res)
    finally:
        _lock.release()


def listar(db: Db, ws: Workspace) -> list[dict]:
    rows = {r.canal: r for r in db.scalars(select(ScreeningCanal).where(ScreeningCanal.workspace_id == ws.id))}
    return [{"canal": c, "status": rows[c].status, "resumo": rows[c].resumo, "coletado_em": rows[c].coletado_em, "dados": rows[c].dados}
            if c in rows else {"canal": c, "status": "nunca", "resumo": "", "coletado_em": None, "dados": {}} for c in CANAIS]


def campanhas_da_vertical(db: Db, ws: Workspace, vertical: str) -> list[dict]:
    """Campanhas anteriores (de todos os canais) que o nome liga a esta vertical."""
    out = []
    for r in db.scalars(select(ScreeningCanal).where(ScreeningCanal.workspace_id == ws.id)):
        for c in (r.dados or {}).get("campanhas") or []:
            if c.get("vertical") == vertical:
                out.append({"canal": r.canal, **c})
        for conta in (r.dados or {}).get("contas") or []:
            for m in conta.get("modelos") or []:
                if m.get("vertical") == vertical:
                    out.append({"canal": r.canal, "tipo": "modelo", **m})
    return out


def iniciar_rotina(intervalo_h: int = 24, atraso_s: int = 90) -> None:
    """Thread do processo: espera o boot, roda se o último screening tem mais de `intervalo_h` e repete."""
    def laco():
        from bx.db.session import factory
        time.sleep(atraso_s)
        while True:
            try:
                with factory()() as db:
                    ult = db.scalar(select(ScreeningCanal.coletado_em).order_by(ScreeningCanal.coletado_em.desc()).limit(1))
                    if ult is None or datetime.now(timezone.utc) - ult > timedelta(hours=intervalo_h):
                        rodar(db)
            except Exception:
                pass
            time.sleep(3600)
    threading.Thread(target=laco, daemon=True, name="screening").start()
