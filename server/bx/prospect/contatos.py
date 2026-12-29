"""Já chamamos esta empresa? Cruza cada lead com tudo que a operação já tocou, em todos os canais.

Fontes (local, barato, roda em todos os leads):
- pessoas/conversas do Chatwoot já gravadas (WhatsApp, e-mail, Instagram...): telefone/e-mail exatos, com data
  da última mensagem nossa e da última do contato;
- fotos do scanner (todas as contas do Chatwoot): e-mail exato; telefone só mascarado → "provável";
- saídas do executor já enviadas para o lead (mensagem, e-mail);
- contas do CRM (nome/domínio) e leads aprovados antes;
- disparos da operação antiga (importação única);
- lista do Apollo (contatos/contas; em sequência = já chamado por e-mail pelo Apollo).
Ao vivo (só para os leads que chegam ao fim do pipeline): busca o telefone e o e-mail em todas as contas do Chatwoot.
Nada disso vai para o modelo de IA: no lead fica só canal, data e onde (sem telefone/e-mail)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from bx.policy.suppression import key_hash


def _variantes(e164: str | None) -> set[str]:
    """+55 DD 9XXXX-XXXX e o mesmo número sem o 9 (cadastro antigo), e vice-versa."""
    d = "".join(c for c in e164 or "" if c.isdigit())
    if not d:
        return set()
    out = {"+" + d}
    if d.startswith("55") and len(d) == 13 and d[4] == "9":
        out.add("+" + d[:4] + d[5:])
    if d.startswith("55") and len(d) == 12 and d[4] in "6789":
        out.add("+" + d[:4] + "9" + d[4:])
    return out


def _mask(e164: str) -> str:
    d = "".join(c for c in e164 if c.isdigit())
    return f"+{d[:4]}•••{d[-4:]}"


def _quando(*vs) -> str | None:
    vals = []
    for v in vs:
        if v is None:
            continue
        if isinstance(v, (int, float)):
            v = datetime.fromtimestamp(v, timezone.utc)
        vals.append(v.isoformat()[:10] if isinstance(v, datetime) else str(v)[:10])
    return max(vals) if vals else None


class Indice:
    def __init__(self):
        self.por: dict[str, list[dict]] = {}

    def add(self, chave: str | None, hit: dict) -> None:
        if chave:
            self.por.setdefault(chave, []).append(hit)

    def get(self, chave: str | None) -> list[dict]:
        return self.por.get(chave or "", [])


def indice(db, ws, apollo_path: Path | None = None) -> Indice:
    from bx.db.models import Account, Conversation, ExecAction, Person, ScanSnapshot
    from bx.prospect.enrich import nome_base
    ix = Indice()
    convs: dict = {}
    for c in db.scalars(select(Conversation).where(Conversation.workspace_id == ws.id, Conversation.person_id.is_not(None))):
        convs.setdefault(c.person_id, []).append(c)
    for p in db.scalars(select(Person).where(Person.workspace_id == ws.id)):
        cs = convs.get(p.id, [])
        nossa = [c.last_outbound_at for c in cs if c.last_outbound_at]
        hit = {"canal": ",".join(sorted({c.channel for c in cs})) or "contato", "onde": "Chatwoot/CRM",
               "chamado": bool(nossa), "quando": _quando(*nossa, *(c.last_inbound_at for c in cs)),
               "certeza": "certo"}
        for t in _variantes(p.phone_e164):
            ix.add("tel:" + key_hash(t), hit)
        if p.email:
            ix.add("email:" + key_hash(p.email), hit)
    for s in db.scalars(select(ScanSnapshot).where(ScanSnapshot.workspace_id == ws.id)
                        .order_by(ScanSnapshot.generated_at.desc()).limit(3)):
        for c in s.conversations or []:
            hit = {"canal": "chatwoot", "onde": f"Chatwoot conta {c.get('account_id')}",
                   "chamado": c.get("iniciada_por") == "nos" or any(m.get("de") == "nos" for m in c.get("historico") or []),
                   "quando": _quando(c.get("ultima_atividade"))}
            if c.get("email"):
                ix.add("email:" + key_hash(c["email"]), hit | {"certeza": "certo"})
            if c.get("telefone") and "•" in c["telefone"]:
                ix.add("mask:" + c["telefone"], hit | {"certeza": "provavel"})
    for a in db.scalars(select(ExecAction).where(ExecAction.workspace_id == ws.id, ExecAction.status == "enviado",
                                                 ExecAction.destino_ref.like("lead:%"))):
        ix.add(a.destino_ref, {"canal": a.tipo, "onde": f"executor ({a.atuacao})", "chamado": True,
                               "quando": _quando(a.updated_at), "certeza": "certo"})
    for acc in db.scalars(select(Account).where(Account.workspace_id == ws.id)):
        hit = {"canal": "crm", "onde": f"conta no CRM ({acc.source or 'manual'})", "chamado": acc.source != "receita_cnpj",
               "quando": _quando(acc.created_at), "certeza": "certo" if acc.domain else "provavel"}
        ix.add("org:" + nome_base(acc.name), hit)
        if acc.domain:
            ix.add("dom:" + acc.domain.lower().removeprefix("www."), hit)
    from bx.importar_tudo import caminho_operacao
    op = caminho_operacao(ws.slug)
    if op.exists():                                   # disparos da operação antiga (só hash do telefone)
        for h, quando, onde in json.loads(op.read_text()):
            ix.add("tel:" + h, {"canal": "whatsapp", "onde": onde, "chamado": True, "quando": quando, "certeza": "certo"})
    if apollo_path and apollo_path.exists():
        ap = json.loads(apollo_path.read_text())
        for c in ap.get("contatos") or []:
            hit = {"canal": "apollo", "onde": "Apollo" + (" (em sequência)" if c.get("sequencia") else " (na lista)"),
                   "chamado": bool(c.get("sequencia")), "quando": _quando(c.get("ultimo")), "certeza": "certo",
                   "apollo": {k: c.get(k) for k in ("nome", "cargo", "linkedin", "estagio", "sequencia")}}
            if c.get("e"):
                ix.add("email:" + c["e"], hit)
            for t in c.get("t") or []:
                ix.add("tel:" + t, hit)
            if c.get("dom"):
                ix.add("dom:" + c["dom"], hit | {"certeza": "provavel"})
            if c.get("org"):
                ix.add("org:" + c["org"], hit | {"certeza": "provavel"})
        for a in ap.get("contas") or []:
            hit = {"canal": "apollo", "onde": "Apollo (conta na lista)", "chamado": False, "quando": None, "certeza": "provavel"}
            ix.add("org:" + (a.get("org") or ""), hit)
            if a.get("dom"):
                ix.add("dom:" + a["dom"], hit)
    return ix


def checar(lead, ix: Indice) -> dict:
    from bx.prospect.enrich import nome_base
    enr = lead.enrichment or {}
    tels = {lead.phone_e164, *(p.get("e164") for p in lead.phones or []), enr.get("telefone_comercial"), enr.get("whatsapp_publico")}
    hits = []
    for t in filter(None, tels):
        for v in _variantes(t):
            hits += ix.get("tel:" + key_hash(v))
            hits += ix.get("mask:" + _mask(v))
    if lead.email:
        hits += ix.get("email:" + key_hash(lead.email))
    hits += ix.get(f"lead:{lead.id}")
    for nome in filter(None, (lead.razao_social, lead.nome_fantasia)):
        nb = nome_base(nome)
        if len(nb) >= 5:
            hits += ix.get("org:" + nb)
    site = (enr.get("site_oficial") or "").lower().split("://", 1)[-1].split("/", 1)[0].removeprefix("www.")
    if site:
        hits += ix.get("dom:" + site)
    vistos, canais = set(), []
    for h in hits:
        k = (h["canal"], h["onde"], h.get("quando"))
        if k not in vistos:
            vistos.add(k)
            canais.append({x: h.get(x) for x in ("canal", "onde", "quando", "certeza", "chamado")})
    chamados = [c for c in canais if c["chamado"]]
    out = {"chamado": bool(chamados), "conhecido": bool(canais),
           "certeza": "certo" if any(c["certeza"] == "certo" for c in chamados) else ("provavel" if chamados else None),
           "ultimo": max((c["quando"] for c in chamados if c["quando"]), default=None), "canais": canais[:12]}
    ap = next((h["apollo"] for h in hits if h.get("apollo")), None)
    if ap:
        out["apollo"] = ap
    return out


def marcar(db, ws, leads, ix: Indice | None = None, apollo_path: Path | None = None) -> dict:
    from bx.prospect import service as S
    ix = ix or indice(db, ws, apollo_path)
    agora = datetime.now(timezone.utc)
    n = ch = 0
    for l in leads:
        vivo = (l.historico or {}).get("chatwoot_vivo")
        l.historico = checar(l, ix) | ({"chatwoot_vivo": vivo} if vivo else {})
        if vivo and vivo.get("chamado"):
            l.historico["chamado"], l.historico["certeza"] = True, "certo"
            l.historico["canais"] = [vivo] + l.historico["canais"][:11]
        l.historico_em = agora
        l.score, l.score_reasons = S.pontuar(l, S.icp(db, ws, l.vertical))
        n += 1
        ch += bool(l.historico.get("chamado"))
    return {"checados": n, "ja_chamados": ch}


# ------------------------------------------------------------------ Chatwoot ao vivo (todas as contas)

def chatwoot_vivo(leads, http=None) -> dict:
    """Procura telefone e e-mail de cada lead em todas as contas do Chatwoot. Só leitura."""
    from bx import cofre
    from bx.scanner.chatwoot import _client, _get
    from bx.settings import get_settings
    tok = cofre.get("chatwoot_token")
    if not tok:
        return {"pulado": "sem token do Chatwoot"}
    http = http or _client(get_settings().chatwoot_url, tok, timeout=20)
    contas = [a["id"] for a in _get(http, "/api/v1/profile").get("accounts", [])]
    n = 0
    for l in leads:
        termos = {t[3:] if t.startswith("+55") else t.lstrip("+") for t in filter(None, (l.phone_e164, (l.enrichment or {}).get("telefone_comercial")))}
        termos = {t[-8:] for t in termos if len(t) >= 8}          # últimos 8 dígitos: pega com e sem 9, com e sem DDI
        if l.email:
            termos.add(l.email)
        achou = None
        for aid in contas:
            for q in termos:
                d = _get(http, f"/api/v1/accounts/{aid}/contacts/search", {"q": q, "include_contacts": "true"})
                for c in (d.get("payload") or [])[:3]:
                    alvo = (c.get("phone_number") or "") + " " + (c.get("email") or "")
                    if q not in alvo:
                        continue
                    cv = _get(http, f"/api/v1/accounts/{aid}/contacts/{c['id']}/conversations").get("payload") or []
                    achou = {"canal": "chatwoot", "onde": f"Chatwoot conta {aid}", "certeza": "certo",
                             "chamado": bool(cv), "conversas": len(cv),
                             "quando": _quando(*(x.get("last_activity_at") for x in cv)) if cv else None}
                    break
                if achou:
                    break
            if achou:
                break
        h = dict(l.historico or {})
        h["chatwoot_vivo"] = achou or {"canal": "chatwoot", "chamado": False, "onde": "Chatwoot (todas as contas)", "conversas": 0}
        h["chatwoot_vivo"]["em"] = datetime.now(timezone.utc).isoformat()[:10]
        l.historico = h
        n += 1
    return {"checados_ao_vivo": n}
