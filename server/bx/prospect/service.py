"""Orquestração da prospecção Brasil: importar → validar → pontuar → enriquecer → aprovar para o CRM.

Etapas e origem (Binaryxz/docs, prospeccao-fintech):
  1. filtro CNAE com pesos / palavra-chave / capital   (filtro_cnae.sql, filtrar_cnpjs_local.py)
  2. decisor provável pelos sócios                     (socios_decisor.sql) — guardamos nome e cargo, nunca CPF
  2.6 validação de formato de telefone                 (validar_telefone.py)
  3. enriquecimento com fontes + filtro de porte       (enrich_leads_gratis.py, agentic_enrich.py, filtrar_porte_empresa.py)
  4. planilha final / importação                       (build_planilha_final.py, adaptar_formato_importacao.py)
Nada aqui envia mensagem: aprovar só cria Conta/Pessoa no CRM; o disparo segue o portão de política, consentimento e
supressão, com os canais em off/dry_run até a homologação.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session as Db

from bx.db.models import (Account, IdentityMapping, IntegrationSetting, KillSwitchRow, Person, ProspectBatch,
                          ProspectLead, Workspace)
from bx.policy.suppression import key_hash, suppressed_hashes
from bx.prospect import cnpj as C
from bx.prospect import perfis as P
from bx.prospect.phone import validar

INTEGRATION = "prospect"
ICP_PADRAO = {"limiar": C.LIMIAR_PADRAO, "capital_maximo": C.CAPITAL_MAXIMO_PADRAO, "max_funcionarios": 50,
              "ufs": [], "buscar_decisor": True, "lote_enriquecimento": 25}


def setting(db: Db, ws: Workspace) -> IntegrationSetting:
    row = db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id,
                                                     IntegrationSetting.integration == INTEGRATION))
    if row is None:
        row = IntegrationSetting(workspace_id=ws.id, integration=INTEGRATION, mode="off", config={})
        db.add(row)
        db.flush()
    return row


def icp(db: Db, ws: Workspace, vertical: str | None = None) -> dict:
    """ICP do Fintech (o original) ou de uma vertical: padrão do perfil do setor + o que o dono salvou na tela."""
    cfg = setting(db, ws).config or {}
    if not vertical or vertical == P.PADRAO:
        return {**ICP_PADRAO, **cfg.get("icp", {}), "vertical": P.PADRAO}
    p = P.perfil(vertical)
    base = {**ICP_PADRAO, "limiar": p["limiar"], "capital_maximo": p["capital_maximo"], "capital_minimo": p["capital_minimo"],
            "max_funcionarios": p["max_funcionarios"]}
    return {**base, **(cfg.get("icp_vertical") or {}).get(vertical, {}), "vertical": vertical}


def mode(db: Db, ws: Workspace) -> str:
    killed = db.scalar(select(KillSwitchRow.id).where(
        KillSwitchRow.workspace_id == ws.id, KillSwitchRow.released_at.is_(None),
        (KillSwitchRow.scope == "workspace") | ((KillSwitchRow.scope == "integration") & (KillSwitchRow.value == INTEGRATION))))
    return "off" if killed else setting(db, ws).mode


# ----------------------------------------------------------------------------- pontuação (explicável)

def pontuar(lead: ProspectLead, cfg: dict) -> tuple[float, list[str]]:
    pts, why = 0.0, []
    perfil = P.perfil(getattr(lead, "vertical", None) or cfg.get("vertical"))
    setor = perfil is not P.PERFIS[P.PADRAO]

    def add(n: float, motivo: str):
        nonlocal pts
        pts += n
        why.append(f"{'+' if n >= 0 else ''}{n:g} {motivo}")

    add(round(lead.match_cnae * 40, 1), f"aderência CNAE {lead.match_cnae:.0%}")
    if lead.palavra_chave:
        add(10, f"nome com '{lead.palavra_chave}'")
    if lead.decisor_nome:
        add(10 if lead.decisor_admin else 4, "decisor administrador identificado" if lead.decisor_admin else "sócio identificado")
    tipos = {p.get("tipo") for p in lead.phones if p.get("status") == "valido"}
    if "celular" in tipos:
        add(10, "celular válido")
    elif tipos:
        add(6, "telefone fixo válido")
    if any(p.get("status") == "suspeito_repetido" for p in lead.phones):
        add(-5, "telefone placeholder")
    if lead.email:
        add(4, "e-mail cadastral")
    cap = lead.capital_social or 0
    if not setor:
        if 100_000 <= cap <= (cfg.get("capital_maximo") or 5e6):
            add(8, "capital entre 100 mil e o teto")
        elif cap and cap < 10_000:
            add(-4, "capital muito baixo")
    else:
        piso, teto = cfg.get("capital_minimo") or 0, cfg.get("capital_maximo")
        if cap and cap >= piso and (teto is None or cap <= teto):
            add(8, f"capital dentro do porte do {perfil['nome']}")
        elif cap and cap < piso:
            add(-8, f"capital abaixo do porte do {perfil['nome']} ({piso:,.0f})".replace(",", "."))
        nome = f"{lead.razao_social} {lead.nome_fantasia or ''}"
        for k, n in perfil["bonus"].items():
            if k in C.normaliza(nome):
                add(n, f"'{k}' no nome ({perfil['nome']})")
                break
        ex = P.excluido(perfil, lead.razao_social, lead.nome_fantasia)
        if ex:
            add(-40, f"fora do ICP do {perfil['nome']} ('{ex}')")
        if perfil is P.PERFIS.get("retail") and lead.enrichment and not (lead.enrichment.get("site_oficial")):
            add(-10, "sem canal digital encontrado (Retail exige site ou marketplace)")
    lo, hi = perfil["anos"]
    if lead.inicio_atividade and len(lead.inicio_atividade) >= 4:
        try:
            anos = date.today().year - int(lead.inicio_atividade.replace("-", "")[:4])
            if lo <= anos <= hi:
                add(6, f"{anos} anos de atividade")
            elif anos < 1:
                add(-3, "empresa com menos de 1 ano")
            elif setor and anos < lo:
                add(-4, f"menos de {lo} anos (ICP do {perfil['nome']})")
        except ValueError:
            pass
    e = lead.enrichment or {}
    for k, n, txt in (("site_oficial", 5, "site oficial"), ("linkedin_decisor", 5, "LinkedIn do decisor"),
                      ("telefone_comercial", 3, "telefone comercial público"), ("whatsapp_publico", 3, "WhatsApp comercial")):
        if e.get(k):
            add(n, txt)
    if e.get("porte_ate_limite") == "nao":
        add(-30, f"porte {e.get('porte_linkedin')} acima do limite")
    h = getattr(lead, "historico", None) or {}
    if h.get("chamado"):
        onde = ", ".join(sorted({c["onde"] for c in h.get("canais") or [] if c.get("chamado")}))[:120]
        add(-20 if h.get("certeza") == "certo" else -8,
            f"já chamado{' (provável)' if h.get('certeza') != 'certo' else ''}: {onde}{' em ' + h['ultimo'] if h.get('ultimo') else ''}")
    elif h.get("conhecido"):
        add(0, "já conhecido (" + ", ".join(sorted({c["onde"] for c in h.get("canais") or []}))[:120] + "), nunca chamado")
    if (h.get("apollo") or {}).get("cargo"):
        add(3, f"decisor no Apollo: {h['apollo']['cargo']}")
    if lead.suppressed:
        add(-100, "contato em lista de supressão (opt-out)")
    return round(max(min(pts, 100), 0), 1), why


# ----------------------------------------------------------------------------- importação

def importar(db: Db, ws: Workspace, registros: list[dict], source: str, reference: str | None, actor: str,
             params: dict | None = None, vertical: str | None = None) -> ProspectBatch:
    vertical = vertical if vertical in P.PERFIS else P.PADRAO
    cfg = icp(db, ws, vertical)
    batch = ProspectBatch(workspace_id=ws.id, source=source, reference=reference, params={**(params or {}), "vertical": vertical},
                          created_by=actor)
    db.add(batch)
    db.flush()
    st = {"recebidos": len(registros), "novos": 0, "atualizados": 0, "fora_uf": 0, "suprimidos": 0,
          "tel_validos": 0, "tel_invalidos": 0, "nove_adicionado": 0}
    ufs = {u.upper() for u in cfg.get("ufs") or []}
    existentes = {l.cnpj: l for l in db.scalars(select(ProspectLead).where(
        ProspectLead.workspace_id == ws.id, ProspectLead.cnpj.in_([r["cnpj"] for r in registros])))}
    for r in registros:
        if ufs and (r.get("uf") or "").upper() not in ufs:
            st["fora_uf"] += 1
            continue
        lead = existentes.get(r["cnpj"])
        if lead is None:
            lead = ProspectLead(workspace_id=ws.id, cnpj=r["cnpj"], stage="filtrado")
            db.add(lead)
            existentes[r["cnpj"]] = lead
            st["novos"] += 1
        else:
            st["atualizados"] += 1
        lead.batch_id = batch.id
        lead.vertical = vertical
        lead.razao_social = (r.get("razao_social") or "")[:255] or r["cnpj"]
        lead.nome_fantasia = (r.get("nome_fantasia") or None) and r["nome_fantasia"][:255]
        lead.uf, lead.municipio = (r.get("uf") or None), (str(r.get("municipio") or "")[:80] or None)
        lead.capital_social, lead.inicio_atividade = r.get("capital_social"), (r.get("inicio_atividade") or None)
        lead.cnae_principal, lead.cnaes_alvo = (r.get("cnae_principal") or None), r.get("cnaes_alvo") or []
        lead.match_cnae, lead.motivo_match = r.get("percentual_match_cnae") or 0, r.get("motivo_match") or "cnae"
        lead.palavra_chave, lead.email = r.get("palavra_chave"), r.get("email")
        phones = []
        for bruto in r.get("telefones") or []:
            v = validar(bruto)
            v["bruto"] = bruto[-4:].rjust(len(bruto), "•")  # o bruto completo já está no e164; aqui só a máscara
            phones.append(v)
            st["tel_validos" if v["status"] == "valido" else "tel_invalidos"] += 1
            st["nove_adicionado"] += int(v["nove_adicionado"])
        lead.phones = phones
        boas = [p for p in phones if p["status"] == "valido"]
        boas.sort(key=lambda p: p["tipo"] != "celular")
        lead.phone_e164 = boas[0]["e164"] if boas else None
        d = r.get("decisor") or {}
        lead.decisor_nome = (d.get("nome") or None) and d["nome"][:255]
        lead.decisor_qualificacao = C.QUALIFICACOES.get(d.get("qualificacao") or "", d.get("qualificacao") or None)
        lead.decisor_admin = d.get("administrador") if d else None
        if lead.stage == "filtrado" and (lead.phone_e164 or lead.email):
            lead.stage = "validado"
    db.flush()
    _supressao(db, ws, list(existentes.values()))
    st["suprimidos"] = sum(1 for l in existentes.values() if l.suppressed)
    for l in existentes.values():
        l.score, l.score_reasons = pontuar(l, cfg)
    batch.stats = st
    return batch


def _supressao(db: Db, ws: Workspace, leads: list[ProspectLead]) -> None:
    chaves = {}
    for l in leads:
        for k in filter(None, [l.email, l.phone_e164, *(p.get("e164") for p in l.phones),
                               (l.enrichment or {}).get("telefone_comercial"), (l.enrichment or {}).get("whatsapp_publico")]):
            chaves.setdefault(key_hash(k), []).append(l)
    hit = suppressed_hashes(db, ws.id, set(chaves))
    for l in leads:
        l.suppressed = False
    for h in hit:
        for l in chaves[h]:
            l.suppressed = True


def csv_para_registros(texto: str, vertical: str | None = None) -> list[dict]:
    """CSV com cabeçalho no formato leads_com_socios.csv (BigQuery ou filtrar_cnpjs_local.py). Com vertical, os CNAEs e
    as palavras-chave são os do setor (perfis.py)."""
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=True, encoding="utf-8") as fh:
        fh.write(texto)
        fh.flush()
        regs = C.de_csv(fh.name)
    if vertical and vertical != P.PADRAO:
        p = P.perfil(vertical)
        for r in regs:
            r["percentual_match_cnae"], r["cnaes_alvo"] = P.match_cnae(p, r.get("cnae_principal"), r.get("cnae_secundaria"))
            r["palavra_chave"] = P.palavra_chave(p, r.get("razao_social"), r.get("nome_fantasia"))
            r["excluido"] = P.excluido(p, r.get("razao_social"), r.get("nome_fantasia"))
            r["motivo_match"] = "cnae" if r["percentual_match_cnae"] >= p["limiar"] else "palavra_chave"
    return regs


def no_icp(r: dict, cfg: dict) -> bool:
    if r.get("excluido"):
        return False
    if not (r["percentual_match_cnae"] >= cfg["limiar"] or r["palavra_chave"]):
        return False
    cap = r.get("capital_social") or 0
    if cfg.get("capital_maximo") is not None and cap > cfg["capital_maximo"]:
        return False
    if cfg.get("capital_minimo") and cap and cap < cfg["capital_minimo"] * 0.5:   # metade do piso: abaixo disso nem entra
        return False
    return True


# ----------------------------------------------------------------------------- enriquecimento

AGENTE_POR_VEZ, AGENTE_PARALELO = 6, 2   # dois navegadores na plat


def enriquecer(db: Db, ws: Workspace, search_factory, juiz=None, limite: int | None = None, ids: list | None = None,
               vertical: str | None = None) -> dict:
    """Roda o enriquecimento nos melhores leads ainda não enriquecidos. off → nada; dry_run → só diz o que buscaria."""
    m = mode(db, ws)
    cfg = icp(db, ws, vertical)
    q = select(ProspectLead).where(ProspectLead.workspace_id == ws.id, ProspectLead.stage.in_(("filtrado", "validado")),
                                   ProspectLead.suppressed.is_(False), ProspectLead.enriched_at.is_(None))
    if vertical:
        q = q.where(ProspectLead.vertical == vertical)
    if ids:
        q = q.where(ProspectLead.id.in_(ids))
    leads = list(db.scalars(q.order_by(ProspectLead.score.desc()).limit(limite or cfg["lote_enriquecimento"])))
    if m == "off":
        return {"modo": m, "pendentes": len(leads), "enriquecidos": 0, "nota": "integração prospect em off"}
    if not leads:
        return {"modo": m, "pendentes": 0, "enriquecidos": 0}
    if m != "on":
        return {"modo": m, "pendentes": len(leads), "enriquecidos": 0,
                "nota": f"{m}: buscaria até {4 * len(leads)} consultas públicas para {len(leads)} empresas; nada enviado"}
    search = search_factory()
    from bx.prospect import agente_plat
    from bx.prospect.enrich import Lead, investigar
    via = "brave"
    if search is None:
        if not agente_plat.disponivel():
            return {"modo": "sem_chave", "pendentes": len(leads), "enriquecidos": 0,
                    "nota": "sem busca na internet (Brave ou navegador da Binary plat): os leads seguem com telefone, e-mail e sócio da Receita"}
        via = "plat_navegador"
        leads = leads[:AGENTE_POR_VEZ]   # o agente leva 1 a 2 min por empresa: lotes pequenos, o resto fica para a próxima rodada
        from concurrent.futures import ThreadPoolExecutor
        alvos = [Lead(l.razao_social, l.nome_fantasia, l.municipio, l.uf, l.decisor_nome) for l in leads]
        with ThreadPoolExecutor(max_workers=AGENTE_PARALELO) as ex:
            achados = list(ex.map(lambda x: agente_plat.investigar_agente(x, cfg.get("max_funcionarios"),
                                                                           cfg.get("buscar_decisor", True)), alvos))
    feitos = descartados = 0
    for i, l in enumerate(leads):
        e = achados[i] if via == "plat_navegador" else investigar(
            Lead(l.razao_social, l.nome_fantasia, l.municipio, l.uf, l.decisor_nome), search,
            cfg.get("max_funcionarios"), cfg.get("buscar_decisor", True), juiz)
        l.enrichment, l.enriched_at = e, datetime.now(timezone.utc)
        if l.stage in ("filtrado", "validado"):
            l.stage = "enriquecido"
        if e.get("porte_ate_limite") == "nao":
            l.stage, l.discard_reason = "descartado", f"porte {e.get('porte_linkedin')} acima de {cfg.get('max_funcionarios')}"
            descartados += 1
        feitos += 1
    _supressao(db, ws, leads)
    for l in leads:
        l.score, l.score_reasons = pontuar(l, icp(db, ws, l.vertical))
    return {"modo": m, "pendentes": 0, "enriquecidos": feitos, "descartados_porte": descartados, "vertical": vertical, "via": via}


# ----------------------------------------------------------------------------- decisão humana

def aprovar(db: Db, ws: Workspace, lead: ProspectLead, actor: str) -> Account:
    """Lead aprovado vira Conta (+ Pessoa do decisor) no modelo canônico. Não dispara nada."""
    if lead.suppressed:
        raise ValueError("contato em lista de supressão")
    acc = db.get(Account, lead.account_id) if lead.account_id else None
    if acc is None:
        mapped = db.scalar(select(IdentityMapping).where(IdentityMapping.workspace_id == ws.id, IdentityMapping.system == "receita",
                                                         IdentityMapping.entity == "account", IdentityMapping.external_id == lead.cnpj))
        acc = db.get(Account, mapped.internal_id) if mapped else None
    site = (lead.enrichment or {}).get("site_oficial")
    if acc is None:
        acc = Account(workspace_id=ws.id, name=lead.nome_fantasia or lead.razao_social, country="BR", source="receita_cnpj",
                      domain=(site.split("://", 1)[-1] if site else None), score=lead.score, score_reasons=lead.score_reasons)
        db.add(acc)
        db.flush()
        db.add(IdentityMapping(workspace_id=ws.id, system="receita", entity="account", external_id=lead.cnpj, internal_id=acc.id))
        if lead.decisor_nome:
            db.add(Person(workspace_id=ws.id, account_id=acc.id, name=lead.decisor_nome, persona="decisor"))
        if lead.phone_e164 or lead.email:
            db.add(Person(workspace_id=ws.id, account_id=acc.id, name=f"Contato {acc.name}"[:255], persona="empresa",
                          phone_e164=lead.phone_e164, email=lead.email))
    lead.account_id, lead.stage = acc.id, "aprovado"
    lead.decided_by, lead.decided_at, lead.discard_reason = actor, datetime.now(timezone.utc), None
    return acc


def por_vertical(db: Db, ws: Workspace) -> dict:
    rows = db.execute(select(ProspectLead.vertical, ProspectLead.stage, func.count()).where(ProspectLead.workspace_id == ws.id)
                      .group_by(ProspectLead.vertical, ProspectLead.stage)).all()
    out: dict = {v: {"total": 0} for v in P.PERFIS}
    for v, st, n in rows:
        d = out.setdefault(v, {"total": 0})
        d[st] = n
        d["total"] += n
    return out


def resumo(db: Db, ws: Workspace) -> dict:
    por_estagio = dict(db.execute(select(ProspectLead.stage, func.count()).where(ProspectLead.workspace_id == ws.id)
                                  .group_by(ProspectLead.stage)).all())
    por_uf = db.execute(select(ProspectLead.uf, func.count()).where(ProspectLead.workspace_id == ws.id,
                        ProspectLead.stage != "descartado").group_by(ProspectLead.uf).order_by(func.count().desc()).limit(8)).all()
    motivos = dict(db.execute(select(ProspectLead.motivo_match, func.count()).where(ProspectLead.workspace_id == ws.id)
                              .group_by(ProspectLead.motivo_match)).all())
    sup = db.scalar(select(func.count()).select_from(ProspectLead).where(ProspectLead.workspace_id == ws.id,
                                                                        ProspectLead.suppressed.is_(True))) or 0
    pend = db.scalar(select(func.count()).select_from(ProspectLead).where(
        ProspectLead.workspace_id == ws.id, ProspectLead.stage.in_(("filtrado", "validado")),
        ProspectLead.suppressed.is_(False), ProspectLead.enriched_at.is_(None))) or 0
    return {"por_estagio": {s: por_estagio.get(s, 0) for s in ("filtrado", "validado", "enriquecido", "aprovado", "descartado")},
            "por_uf": [{"uf": u or "—", "n": n} for u, n in por_uf], "por_motivo": motivos, "suprimidos": sup,
            "pendentes_enriquecimento": pend, "total": sum(por_estagio.values())}


def exportar_csv(leads: list[ProspectLead]) -> str:
    """Formato de importação do adaptar_formato_importacao.py: nome, primeiro_nome, telefone, email, regiao, valor."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["nome", "primeiro_nome", "telefone", "email", "regiao", "valor", "cnpj", "score", "decisor"])
    for l in leads:
        e = l.enrichment or {}
        tel = e.get("telefone_comercial") or e.get("whatsapp_publico") or l.phone_e164 or ""
        base = l.nome_fantasia or l.razao_social
        w.writerow([l.razao_social, (base.split() or [""])[0].title(), tel.lstrip("+"), l.email or "", l.municipio or "",
                    "", l.cnpj, l.score, l.decisor_nome or ""])
    return buf.getvalue()
