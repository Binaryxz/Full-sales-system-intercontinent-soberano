"""Varredura somente leitura do Chatwoot (+ números e modelos na Meta).

Produz um snapshot JSON: contas → caixas (WhatsApp, e-mail, Instagram, API), conversas ativas na janela com
histórico, desempenho de cada abertura de disparo (enviada, entregue, lida, falhou, respondeu, positivo, SAIR,
reclamação, robô), etapas/etiquetas dos agentes, estado das ligações e achados (o que vai bem e mal).
"""
from __future__ import annotations

import os
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable

import httpx

from bx.scanner.classify import abertura, classificar

STATUS_OUT = ("sent", "delivered", "read", "failed")
CALL_LABELS = ("ligar", "call-ok", "nao-ligar", "ligacao-em-andamento", "ligacao-sem-resposta", "ligacao-falhou",
               "ligacao-concluida", "ligacao-agendada")
ETAPA_ATTRS = ("core_etapa", "etapa", "stage", "ligacao_perfil", "ligacao_tentativas", "proxima_ligacao_em",
               "core_publico", "nao_contatar", "variante", "experimento", "lead_stage")


def _client(base: str, token: str | None, timeout: float = 40) -> httpx.Client:
    verify = os.environ.get("SSL_CERT_FILE") or True
    return httpx.Client(base_url=base.rstrip("/"), headers={"api_access_token": token or "x"}, timeout=timeout,
                        verify=verify)


def _get(http: httpx.Client, path: str, params: dict | None = None, tries: int = 4):
    for i in range(tries):
        try:
            r = http.get(path, params=params)
            if r.status_code == 429 or r.status_code >= 500:
                raise httpx.HTTPStatusError("retry", request=r.request, response=r)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError):
            if i == tries - 1:
                raise
            time.sleep(1.5 * (i + 1))


def _mask(phone: str | None) -> str | None:
    d = "".join(c for c in phone or "" if c.isdigit())
    return f"+{d[:4]}•••{d[-4:]}" if len(d) >= 8 else (phone or None)


def scan(base_url: str, token: str | None = None, days: int = 30, max_conv_per_account: int = 6000,
         history_msgs: int = 40, workers: int = 8, accounts: list[int] | None = None,
         meta: Callable[[str, dict | None], dict] | None = None, log: Callable[[str], None] = print) -> dict:
    http = _client(base_url, token)
    now = int(time.time())
    cutoff = now - days * 86400
    prof = _get(http, "/api/v1/profile")
    contas = [a for a in prof.get("accounts", []) if not accounts or a["id"] in accounts]
    snap: dict = {"generated_at": datetime.now(timezone.utc).isoformat(), "source": base_url, "window_days": days,
                  "accounts": [], "inboxes": [], "openings": [], "conversations": [], "labels": {}, "stages": {},
                  "calls": {}, "meta_numbers": [], "meta_templates": [], "findings": []}
    for acc in contas:
        aid = acc["id"]
        inboxes = _get(http, f"/api/v1/accounts/{aid}/inboxes").get("payload", [])
        totals = _get(http, f"/api/v1/accounts/{aid}/conversations/meta", {"status": "all"}).get("meta", {})
        opens = _get(http, f"/api/v1/accounts/{aid}/conversations/meta", {"status": "open"}).get("meta", {})
        snap["accounts"].append({"id": aid, "name": acc["name"], "total": totals.get("all_count"),
                                 "open": opens.get("all_count"), "unassigned": totals.get("unassigned_count")})
        imap = {}
        for ib in inboxes:
            pc = ib.get("provider_config") or {}
            info = {"account_id": aid, "account": acc["name"], "id": ib["id"], "name": ib["name"],
                    "channel": (ib.get("channel_type") or "").replace("Channel::", ""),
                    "phone": ib.get("phone_number"), "email": ib.get("email"),
                    "phone_number_id": pc.get("phone_number_id"), "waba_id": pc.get("business_account_id"),
                    "greeting": bool(ib.get("greeting_enabled")), "csat": bool(ib.get("csat_survey_enabled")),
                    "working_hours": bool(ib.get("working_hours_enabled"))}
            imap[ib["id"]] = info
            snap["inboxes"].append(info)
        # conversas ativas na janela (ordem: última atividade desc)
        convs, page = [], 1
        while len(convs) < max_conv_per_account:
            d = _get(http, f"/api/v1/accounts/{aid}/conversations",
                     {"status": "all", "page": page, "sort_by": "last_activity_at_desc"}).get("data", {})
            lote = d.get("payload", [])
            if not lote:
                break
            dentro = [c for c in lote if (c.get("last_activity_at") or 0) >= cutoff]
            convs.extend(dentro)
            if len(dentro) < len(lote):
                break
            page += 1
        log(f"conta {aid} {acc['name']}: {len(convs)} conversas ativas em {days} dias")

        def historico(c: dict) -> tuple[dict, list[dict]]:
            msgs, before = [], None
            while len(msgs) < history_msgs:
                p = {"before": before} if before else None
                lote = _get(http, f"/api/v1/accounts/{aid}/conversations/{c['id']}/messages", p).get("payload", [])
                if not lote:
                    break
                msgs = lote + msgs
                before = lote[0]["id"]
                if len(lote) < 20:
                    break
            return c, msgs[-history_msgs:]

        with ThreadPoolExecutor(workers) as ex:
            resultados = list(ex.map(historico, convs))
        _agregar(snap, aid, acc["name"], imap, resultados, cutoff)
    if meta:
        _meta(snap, meta, log)
    snap["findings"] = achados(snap)
    return snap


def _agregar(snap: dict, aid: int, aname: str, imap: dict, resultados: list, cutoff: int) -> None:
    labels, stages, calls = Counter(), defaultdict(Counter), Counter()
    ib_stats: dict[int, Counter] = defaultdict(Counter)
    ib_frt: dict[int, list] = defaultdict(list)
    op: dict[tuple, Counter] = defaultdict(Counter)
    op_exemplo: dict[tuple, str] = {}
    for c, msgs in resultados:
        ib = c.get("inbox_id")
        st = ib_stats[ib]
        st["conversas_ativas"] += 1
        for l in c.get("labels") or []:
            labels[l] += 1
            if l in CALL_LABELS or l.startswith("ligac"):
                calls[l] += 1
        attrs = {**(c.get("meta", {}).get("sender", {}).get("custom_attributes") or {}), **(c.get("custom_attributes") or {})}
        for k in ETAPA_ATTRS:
            if attrs.get(k) not in (None, ""):
                stages[k][str(attrs[k])[:40]] += 1
        if attrs.get("ligacao_id") or attrs.get("ligacao_perfil"):
            calls["com_ligacao_registrada"] += 1
        publicas = [m for m in msgs if not m.get("private") and m.get("message_type") in (0, 1)]
        if not publicas:
            continue
        primeira = publicas[0]
        iniciado_por_nos = primeira.get("message_type") == 1
        st["outbound_iniciadas" if iniciado_por_nos else "inbound_iniciadas"] += 1
        classes = []
        for m in publicas:
            if m.get("message_type") == 1:
                st["msgs_out"] += 1
                if m.get("status") in STATUS_OUT:
                    st[f"out_{m['status']}"] += 1
                if (m.get("content_attributes") or {}).get("external_error"):
                    st["out_erros"] += 1
            else:
                st["msgs_in"] += 1
                classes.append(classificar(m.get("content")))
        for k in classes:
            st[f"in_{k}"] += 1
        humano = any(k in ("positivo", "negativo", "pergunta", "humano") for k in classes)
        if humano:
            st["conversas_com_humano"] += 1
        if any(k == "optout" for k in classes):
            st["conversas_optout"] += 1
        if any(k == "reclamacao" for k in classes):
            st["conversas_reclamacao"] += 1
        if any(k == "positivo" for k in classes):
            st["conversas_positivas"] += 1
        # primeira resposta da equipe a uma mensagem humana do contato
        for i, m in enumerate(publicas):
            if m.get("message_type") == 0 and classificar(m.get("content")) in ("positivo", "pergunta", "humano", "negativo"):
                resp = next((r for r in publicas[i + 1:] if r.get("message_type") == 1), None)
                if resp:
                    ib_frt[ib].append(resp["created_at"] - m["created_at"])
                break
        ultima = publicas[-1]
        if ultima.get("message_type") == 0 and classificar(ultima.get("content")) in ("positivo", "pergunta", "humano") \
                and c.get("status") != "resolved":
            st["sem_resposta_nossa"] += 1
        if iniciado_por_nos:
            chave = (aid, ib, abertura(primeira.get("content")))
            o = op[chave]
            op_exemplo.setdefault(chave, (primeira.get("content") or "")[:400])
            o["enviadas"] += 1
            o[primeira.get("status") or "sem_status"] += 1
            if humano:
                o["resposta_humana"] += 1
            for k in ("positivo", "optout", "reclamacao", "robo"):
                if k in classes:
                    o[k] += 1
        snap["conversations"].append({
            "account_id": aid, "inbox_id": ib, "id": c["id"], "status": c.get("status"), "labels": c.get("labels") or [],
            "contato": (c.get("meta", {}).get("sender", {}).get("name") or "")[:80],
            "telefone": _mask(c.get("meta", {}).get("sender", {}).get("phone_number")),
            "email": c.get("meta", {}).get("sender", {}).get("email"),
            "atributos": {k: attrs[k] for k in list(attrs)[:15]},
            "iniciada_por": "nos" if iniciado_por_nos else "contato", "ultima_atividade": c.get("last_activity_at"),
            "classes": dict(Counter(classes)), "sem_resposta_nossa": ultima.get("message_type") == 0,
            "historico": [{"t": m.get("created_at"), "de": "nos" if m.get("message_type") == 1 else "contato",
                           "status": m.get("status"), "classe": None if m.get("message_type") == 1 else classificar(m.get("content")),
                           "texto": (m.get("content") or ("[" + (m.get("content_type") or "anexo") + "]"))[:600],
                           "autor": ((m.get("sender") or {}).get("name") or "")[:40]} for m in publicas],
        })
    for ib, st in ib_stats.items():
        info = next((x for x in snap["inboxes"] if x["id"] == ib), None)
        if info is None:
            continue
        frt = sorted(ib_frt[ib])
        info["janela"] = dict(st)
        info["primeira_resposta_mediana_min"] = round(frt[len(frt) // 2] / 60, 1) if frt else None
    snap["labels"][str(aid)] = dict(labels.most_common(60))
    snap["stages"][str(aid)] = {k: dict(v.most_common(30)) for k, v in stages.items()}
    snap["calls"][str(aid)] = dict(calls)
    for (a, ib, fp), o in op.items():
        if o["enviadas"] < 5:
            continue
        n = o["enviadas"]
        snap["openings"].append({"account_id": a, "inbox_id": ib, "inbox": imap.get(ib, {}).get("name"),
                                 "abertura": fp, "exemplo": op_exemplo[(a, ib, fp)], **dict(o),
                                 "taxa_resposta": round(o["resposta_humana"] / n, 4),
                                 "taxa_positiva": round(o["positivo"] / n, 4),
                                 "taxa_optout": round(o["optout"] / n, 4), "taxa_reclamacao": round(o["reclamacao"] / n, 4),
                                 "taxa_falha": round(o["failed"] / n, 4),
                                 "taxa_leitura": round(o["read"] / n, 4)})
    snap["openings"].sort(key=lambda x: -x["enviadas"])


def _meta(snap: dict, meta: Callable[[str, dict | None], dict], log) -> None:
    wabas = set()
    for ib in snap["inboxes"]:
        if not ib.get("phone_number_id"):
            continue
        try:
            d = meta(ib["phone_number_id"], {"fields": "display_phone_number,verified_name,quality_rating,messaging_limit_tier,"
                                                       "status,name_status,throughput,platform_type,code_verification_status"})
            try:
                s = meta(f"{ib['phone_number_id']}/settings", None)
                d["calling"] = (s.get("calling") or {}).get("status")
            except Exception as e:
                d["calling"] = f"indisponível ({type(e).__name__})"
            d.update(inbox_id=ib["id"], inbox=ib["name"], account=ib["account"])
            snap["meta_numbers"].append(d)
        except Exception as e:
            snap["meta_numbers"].append({"inbox_id": ib["id"], "inbox": ib["name"], "erro": f"{type(e).__name__}: {str(e)[:120]}"})
        if ib.get("waba_id"):
            wabas.add(ib["waba_id"])
    for w in wabas:
        try:
            d = meta(f"{w}/message_templates", {"fields": "name,category,status,language,quality_score,rejected_reason",
                                                "limit": 200})
            for t in d.get("data", []):
                snap["meta_templates"].append({"waba_id": w, "name": t.get("name"), "category": t.get("category"),
                                               "status": t.get("status"), "language": t.get("language"),
                                               "quality": (t.get("quality_score") or {}).get("score"),
                                               "rejected_reason": t.get("rejected_reason")})
        except Exception as e:
            log(f"modelos da WABA {w}: {type(e).__name__}")


def meta_graph(token: str | None = None, version: str = "v21.0") -> Callable[[str, dict | None], dict]:
    http = httpx.Client(base_url=f"https://graph.facebook.com/{version}", timeout=30,
                        verify=os.environ.get("SSL_CERT_FILE") or True,
                        headers={"Authorization": f"Bearer {token or 'x'}"})

    def run(path: str, params: dict | None) -> dict:
        r = http.get(f"/{path}", params=params)
        r.raise_for_status()
        return r.json()
    return run


def achados(snap: dict) -> list[dict]:
    """O que vai bem e mal, com números. Regras simples e explicáveis (limiares das operações reais)."""
    out = []

    def add(nivel, area, texto, **dados):
        out.append({"nivel": nivel, "area": area, "texto": texto, **dados})
    for n in snap.get("meta_numbers", []):
        q = (n.get("quality_rating") or "").upper()
        if q in ("RED", "YELLOW"):
            add("ruim", "numero", f"{n.get('inbox')} ({n.get('display_phone_number')}) com qualidade {q} na Meta: "
                "pausar disparo frio até voltar a GREEN", inbox_id=n.get("inbox_id"))
        elif q == "GREEN":
            add("bom", "numero", f"{n.get('inbox')} com qualidade GREEN, tier {n.get('messaging_limit_tier')}",
                inbox_id=n.get("inbox_id"))
        if n.get("erro"):
            add("atencao", "numero", f"{n.get('inbox')}: não foi possível ler o número na Meta ({n['erro'][:60]})")
    for o in snap.get("openings", []):
        if o["enviadas"] < 30:
            continue
        base = f"{o['inbox']}: abertura \"{o['abertura'][:60]}…\" ({o['enviadas']} envios)"
        if o["taxa_reclamacao"] >= 0.01:
            add("ruim", "disparo", f"{base} gera reclamação em {o['taxa_reclamacao']:.1%} (limite 1%)")
        if o["taxa_falha"] >= 0.2:
            add("ruim", "disparo", f"{base} falha em {o['taxa_falha']:.0%} (número sem WhatsApp ou bloqueio)")
        if o["taxa_optout"] >= 0.03:
            add("ruim", "disparo", f"{base} gera SAIR em {o['taxa_optout']:.1%}")
        if o["taxa_resposta"] >= 0.08 and o["taxa_reclamacao"] < 0.01:
            add("bom", "disparo", f"{base} tem {o['taxa_resposta']:.1%} de resposta humana e {o['taxa_positiva']:.1%} positiva")
        elif o["taxa_resposta"] < 0.02:
            add("ruim", "disparo", f"{base} quase não gera resposta humana ({o['taxa_resposta']:.1%})")
        t = o["abertura"]
        if "vimos seu interesse" in t or "recebemos seu cadastro" in t or "dando continuidade ao seu atendimento" in t:
            add("ruim", "disparo", f"{base} afirma interesse/cadastro que o contato frio não deu: é o texto que já "
                "gerou reclamação, RED e conta travada na Core")
    for ib in snap.get("inboxes", []):
        j = ib.get("janela") or {}
        if j.get("sem_resposta_nossa", 0) >= 5:
            add("ruim", "atendimento", f"{ib['account']} / {ib['name']}: {j['sem_resposta_nossa']} conversas com pessoa "
                "esperando resposta nossa", inbox_id=ib["id"])
        m = ib.get("primeira_resposta_mediana_min")
        if m is not None and m > 60:
            add("ruim", "atendimento", f"{ib['name']}: primeira resposta mediana de {m:.0f} min (meta: < 60)", inbox_id=ib["id"])
        elif m is not None and m <= 20:
            add("bom", "atendimento", f"{ib['name']}: primeira resposta mediana de {m:.0f} min", inbox_id=ib["id"])
        if ib.get("channel") == "Email" and j:
            add("info", "email", f"{ib['name']}: {j.get('conversas_ativas', 0)} conversas, {j.get('msgs_in', 0)} e-mails "
                f"recebidos e {j.get('msgs_out', 0)} enviados na janela", inbox_id=ib["id"])
        if ib.get("conversas_ativas") is None and not j and ib.get("channel") in ("Whatsapp", "Email"):
            pass
    for aid, c in (snap.get("calls") or {}).items():
        if c:
            add("info", "ligacao", f"conta {aid}: etiquetas de ligação {c}")
    rank = {"ruim": 0, "atencao": 1, "bom": 2, "info": 3}
    out.sort(key=lambda x: rank.get(x["nivel"], 9))
    return out
