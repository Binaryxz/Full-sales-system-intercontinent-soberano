"""Verticais: cada uma no seu universo (produto, ICP, métricas, metas, aprendizado por versão, chats, radar, conteúdo,
rotina e IA). Métricas, metas e aprendizados ficam nas tabelas do executor com a chave `vertical:<code>`."""
from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, true
from sqlalchemy.orm import Session as Db

from bx.auth.core import audit
from bx.db.models import (AIAgentVersion, Goal, ImportBatch, Instruction, Learning, MessageStat, MessageVersion, MetricReading,
                          VConversation, Vertical, VerticalRoutine, Workspace)
from bx.executor import service as ex
from bx.executor.atuacoes import POR_ID
from bx.verticais import importador as imp
from bx.verticais.seed import INSTRUCOES, PAPEIS, VERTICAIS, PAISES

MIN_USOS = 3          # texto usado menos que isso não vira versão (mensagem personalizada)
MIN_AMOSTRA = 20      # versão com menos envios não vira aprendizado
FONTE_IMP = "importacao"
FONTE_AB = "placar_ab"
DIARIAS = ("conversas_iniciadas", "conversas_recebidas", "respostas", "positivas", "conversoes", "optout",
           "mensagens_enviadas", "mensagens_recebidas")


def K(code: str) -> str:
    return f"vertical:{code}"


def taxa(a: float, b: float) -> float | None:
    return round(a / b, 4) if b else None


# ------------------------------------------------------------------ cadastro
def semear(db: Db, ws: Workspace, actor: str = "seed") -> dict:
    """Idempotente: cria o que falta, nunca sobrescreve o que o dono mudou."""
    n = {"verticais": 0, "ias": 0, "rotinas": 0, "metas": 0, "instrucoes": 0}
    for v in [x for x in VERTICAIS if x["workspace"] == ws.slug]:
        row = db.scalar(select(Vertical).where(Vertical.workspace_id == ws.id, Vertical.code == v["code"]))
        if row is None:
            row = Vertical(workspace_id=ws.id, code=v["code"], nome=v["nome"], cor=v["cor"], ordem=v["ordem"], produto=v["produto"],
                           icp=v["icp"], atuacoes=[a for a in v["atuacoes"] if a in POR_ID], chatwoot=v["chatwoot"],
                           radar_produto=v["radar_produto"], marcas=v["marcas"], updated_by=actor)
            db.add(row)
            n["verticais"] += 1
        if not row.paises and v["code"] in PAISES:
            row.paises = PAISES[v["code"]]
        for aid in NOVAS_FRENTES.get(v["code"], ()):
            _adicionar_frente(db, ws, row, aid, actor)
        db.flush()
        for papel, (nome, prompt) in PAPEIS.items():
            if not db.scalar(select(AIAgentVersion.id).where(AIAgentVersion.workspace_id == ws.id, AIAgentVersion.vertical == v["code"],
                                                             AIAgentVersion.papel == papel)):
                db.add(AIAgentVersion(workspace_id=ws.id, vertical=v["code"], papel=papel, nome=nome, motor="abliterated",
                                      modelo="binary-abliterated-flash", versao=1, autor=actor, motivo="versão inicial",
                                      prompt=prompt.format(nome=v["nome"], produto=v["produto"].get("proposta", ""),
                                                           icp="; ".join(v["icp"].get("segmentos", [])))))
                n["ias"] += 1
        if not db.scalar(select(VerticalRoutine.id).where(VerticalRoutine.workspace_id == ws.id, VerticalRoutine.vertical == v["code"])):
            db.add(VerticalRoutine(workspace_id=ws.id, vertical=v["code"], versao=1, autor=actor, motivo="rotina dos repositórios",
                                   texto=rotina_inicial(v)))
            n["rotinas"] += 1
        for metrica, alvo, periodo, direcao, unidade, origem in v["metas"]:
            if not db.scalar(select(Goal.id).where(Goal.workspace_id == ws.id, Goal.atuacao == K(v["code"]), Goal.metrica == metrica,
                                                   Goal.periodo == periodo)):
                db.add(Goal(workspace_id=ws.id, atuacao=K(v["code"]), metrica=metrica, periodo=periodo, alvo=alvo, direcao=direcao,
                            unidade=unidade, origem=origem, updated_by=actor))
                n["metas"] += 1
    textos = set(db.scalars(select(Instruction.texto).where(Instruction.workspace_id == ws.id)))
    for slug, vert, texto in INSTRUCOES:
        if slug == ws.slug and texto not in textos:
            db.add(Instruction(workspace_id=ws.id, vertical=vert, origem="opus", texto=texto, status="registrada", por=actor))
            n["instrucoes"] += 1
    db.flush()
    return n


# frentes criadas depois do cadastro inicial: entram uma vez nas verticais já existentes (se o dono tirar, não volta)
NOVAS_FRENTES = {"agro": ("prospeccao_agro",), "retail": ("prospeccao_retail",)}


def _adicionar_frente(db: Db, ws: Workspace, row: Vertical, aid: str, actor: str) -> None:
    from bx.db.models import AuditEvent as AuditLog
    marca = f"{row.code}:{aid}"
    if aid in (row.atuacoes or []) or aid not in POR_ID or db.scalar(select(AuditLog.id).where(
            AuditLog.workspace_id == ws.id, AuditLog.action == "vertical.frente_nova", AuditLog.target == marca).limit(1)):
        return
    row.atuacoes = [aid] + list(row.atuacoes or [])
    for p in row.paises or []:
        if p.get("codigo") == "BR" and aid not in (p.get("atuacoes") or []):
            p["atuacoes"] = [aid] + list(p.get("atuacoes") or [])
    row.paises = [dict(p) for p in (row.paises or [])]
    atual = rotina_atual(db, ws, row.code)
    if atual is not None:
        a = POR_ID[aid]
        trecho = rotina_inicial({"nome": row.nome, "atuacoes": [aid]}).split("\n", 4)[-1]
        nova_rotina(db, ws, row.code, atual.texto.rstrip() + "\n\n" + trecho, actor, f"nova frente: {a['nome']}")
    audit(db, actor, "vertical.frente_nova", workspace_id=ws.id, target=marca)


def sincronizar(factory) -> None:
    """No boot: frentes, metas, planos e instruções novos do código entram nos workspaces existentes (idempotente)."""
    from bx.db.models import Workspace as W
    with factory()() as db:
        for ws in db.scalars(select(W)):
            if not db.scalar(select(Vertical.id).where(Vertical.workspace_id == ws.id).limit(1)):
                continue
            ex.semear(db, ws, "sistema:boot")
            semear(db, ws, "sistema:boot")
        db.commit()


def rotina_inicial(v: dict) -> str:
    linhas = [f"# Rotina · {v['nome']}", "", "Escrita a partir das rotinas dos repositórios. Reescreva à vontade: cada edição vira versão.", ""]
    for aid in v["atuacoes"]:
        a = POR_ID.get(aid)
        if not a:
            continue
        linhas.append(f"## {a['nome']}")
        for t in a["tarefas"]:
            ag = t["agenda"]
            quando = ", ".join(ag["horarios"]) if ag.get("horarios") else f"a cada {ag.get('intervalo_min')} min ({ag.get('janela')})"
            qtd = f" · {t['quantidade']}" if t.get("quantidade") else ""
            regra = (t.get("params") or {}).get("regra")
            linhas.append(f"- {t['id']} ({t['tipo']}){qtd} · dias {ag.get('dias')} · {quando}" + (f" — {regra}" if regra else ""))
        linhas.append("")
    return "\n".join(linhas)


def lista(db: Db, ws: Workspace) -> list[Vertical]:
    return list(db.scalars(select(Vertical).where(Vertical.workspace_id == ws.id).order_by(Vertical.ordem, Vertical.nome)))


def get(db: Db, ws: Workspace, code: str) -> Vertical | None:
    return db.scalar(select(Vertical).where(Vertical.workspace_id == ws.id, Vertical.code == code))


def rotina_atual(db: Db, ws: Workspace, code: str) -> VerticalRoutine | None:
    return db.scalar(select(VerticalRoutine).where(VerticalRoutine.workspace_id == ws.id, VerticalRoutine.vertical == code)
                     .order_by(VerticalRoutine.versao.desc()).limit(1))


def nova_rotina(db: Db, ws: Workspace, code: str, texto: str, autor: str, motivo: str | None) -> VerticalRoutine:
    atual = rotina_atual(db, ws, code)
    r = VerticalRoutine(workspace_id=ws.id, vertical=code, versao=(atual.versao if atual else 0) + 1, texto=texto[:60000],
                        autor=autor, motivo=motivo)
    db.add(r)
    db.flush()
    audit(db, autor, "vertical.rotina", workspace_id=ws.id, target=code, detail={"versao": r.versao, "motivo": motivo})
    return r


# ------------------------------------------------------------------ IAs
def ias(db: Db, ws: Workspace, code: str) -> dict[str, list[AIAgentVersion]]:
    out: dict[str, list[AIAgentVersion]] = defaultdict(list)
    for r in db.scalars(select(AIAgentVersion).where(AIAgentVersion.workspace_id == ws.id, AIAgentVersion.vertical == code)
                        .order_by(AIAgentVersion.papel, AIAgentVersion.versao.desc())):
        out[r.papel].append(r)
    return out


def ia_ativa(db: Db, ws: Workspace, code: str, papel: str) -> AIAgentVersion | None:
    return db.scalar(select(AIAgentVersion).where(AIAgentVersion.workspace_id == ws.id, AIAgentVersion.vertical == code,
                                                  AIAgentVersion.papel == papel, AIAgentVersion.status == "ativa")
                     .order_by(AIAgentVersion.versao.desc()).limit(1))


def nova_ia(db: Db, ws: Workspace, code: str, papel: str, autor: str, motivo: str | None, prompt: str | None = None,
            modelo: str | None = None, motor: str | None = None, nome: str | None = None) -> AIAgentVersion:
    atual = ia_ativa(db, ws, code, papel)
    ultima = db.scalar(select(func.max(AIAgentVersion.versao)).where(AIAgentVersion.workspace_id == ws.id,
                                                                     AIAgentVersion.vertical == code, AIAgentVersion.papel == papel)) or 0
    if motor and motor not in ("abliterated", "polimata", "opus"):
        raise ValueError("motor deve ser abliterated, polimata ou opus")
    if papel != "video" and (motor or (atual.motor if atual else "")) == "opus":
        raise ValueError("só o vídeo é feito pelo Opus; as demais IAs rodam na Binary plat ou no Polímata")
    r = AIAgentVersion(workspace_id=ws.id, vertical=code, papel=papel[:40], nome=(nome or (atual.nome if atual else papel))[:120],
                       motor=motor or (atual.motor if atual else "abliterated"),
                       modelo=(modelo or (atual.modelo if atual else "binary-abliterated-flash"))[:80],
                       prompt=(prompt or (atual.prompt if atual else ""))[:50000], versao=ultima + 1, autor=autor, motivo=motivo,
                       remoto=dict(atual.remoto) if atual else {})
    if not r.prompt.strip():
        raise ValueError("prompt vazio")
    if atual:
        atual.status = "substituida"
    db.add(r)
    db.flush()
    audit(db, autor, "vertical.ia_versao", workspace_id=ws.id, target=f"{code}/{papel}", detail={"versao": r.versao, "motivo": motivo})
    return r


def prompt_do_sdr(db: Db, ws: Workspace, atuacao: str) -> str | None:
    """Prompt ativo do SDR da vertical que contém a atuação (o executor usa no rascunho)."""
    for v in lista(db, ws):
        if v.ativo and atuacao in (v.atuacoes or []):
            ia = ia_ativa(db, ws, v.code, "sdr")
            if ia:
                return ia.prompt
    return None


def rotina_da_atuacao(db: Db, ws: Workspace, atuacao: str) -> str:
    """Texto da rotina atual das verticais que têm esta atuação (é o roteiro que a IA segue ao escrever)."""
    ts = [r.texto for v in lista(db, ws) if v.ativo and atuacao in (v.atuacoes or []) and (r := rotina_atual(db, ws, v.code))]
    return ts[0] if ts else ""


# ------------------------------------------------------------------ importação
def importar(db: Db, ws: Workspace, v: Vertical, lote: imp.Lote, arquivo: str, por: str) -> dict:
    b = ImportBatch(workspace_id=ws.id, vertical=v.code, arquivo=arquivo[:300], tipo="lote", por=por, resumo={})
    db.add(b)
    db.flush()
    novas = atualizadas = 0
    for c in lote.conversas:
        if not c.msgs:
            continue
        a = imp.analisar(c)
        ms = sorted(c.msgs, key=lambda m: m.t)
        row = db.scalar(select(VConversation).where(VConversation.workspace_id == ws.id, VConversation.vertical == v.code,
                                                    VConversation.chave == c.chave))
        dados = dict(canal=c.canal[:30], contato=(c.contato or None) and c.contato[:160], inicio=ms[0].t, ultima=ms[-1].t,
                     iniciada_por=a.iniciada_por, respondeu=a.respondeu, positivo=a.positivo, converteu=a.converteu,
                     optout=a.optout, mensagens=imp.mascarar_msgs(c), batch_id=b.id)
        if row is None:
            db.add(VConversation(workspace_id=ws.id, vertical=v.code, chave=c.chave, **dados))
            novas += 1
        else:
            for k, val in dados.items():
                setattr(row, k, val)
            atualizadas += 1
    planilha = 0
    for dia, mets in lote.totais.items():
        for met, val in mets.items():
            ex.registrar_leitura(db, ws, K(v.code), met[:60], dia, float(val), "planilha")
            planilha += 1
    db.flush()
    placar = aplicar_placar(db, ws, v.code, lote.placar) if lote.placar else 0
    r = recalcular(db, ws, v.code, por)
    b.tipo = "conversas" if lote.conversas else "placar" if placar and not lote.totais else "totais"
    b.resumo = {"arquivos": lote.arquivos, "conversas_novas": novas, "conversas_atualizadas": atualizadas,
                "leituras_planilha": planilha, "variantes_placar": placar, "avisos": lote.avisos[:50], **r}
    audit(db, por, "vertical.importacao", workspace_id=ws.id, target=v.code, detail={k: b.resumo[k] for k in
          ("arquivos", "conversas_novas", "conversas_atualizadas", "leituras_planilha")})
    return {"lote": str(b.id), **b.resumo}


def _conversa(row: VConversation) -> imp.Conversa:
    return imp.Conversa(row.chave, row.canal, row.contato,
                        [imp.Msg(datetime.fromisoformat(m["t"]), m["de"], m.get("texto") or "") for m in row.mensagens or []])


def aplicar_placar(db: Db, ws: Workspace, code: str, placar: list[dict], dia: str | None = None) -> int:
    """Placar A/B já contado (ex.: variantes.json da Core): cada variante vira versão da sua etapa (abertura_<segmento>)
    e o placar substitui o anterior. A taxa entra no mesmo relatório e nos mesmos aprendizados das conversas importadas."""
    dia = dia or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    n = 0
    for x in placar:
        m = db.scalar(select(MessageVersion).where(MessageVersion.workspace_id == ws.id, MessageVersion.vertical == code,
                                                   MessageVersion.etapa == x["etapa"], MessageVersion.chave == x["chave"]))
        if m is None:
            m = MessageVersion(workspace_id=ws.id, vertical=code, etapa=x["etapa"], chave=x["chave"], versao=0, texto=x["texto"],
                               origem=FONTE_AB, primeiro_uso=None)
            db.add(m)
            db.flush()
        m.texto = x["texto"]
        m.status = "ativa" if x["ativo"] else "arquivada"
        db.execute(delete(MessageStat).where(MessageStat.version_id == m.id, MessageStat.fonte == FONTE_AB))
        db.add(MessageStat(workspace_id=ws.id, version_id=m.id, dia=dia, fonte=FONTE_AB, enviadas=x["enviadas"],
                           respostas=x["respostas"], positivas=x["positivas"], conversoes=0, optout=0))
        n += 1
    db.flush()
    return n


def recalcular(db: Db, ws: Workspace, code: str, por: str = "sistema") -> dict:
    """Refaz versões, estatística por versão e dia, leituras diárias e aprendizados a partir de todas as conversas."""
    usos: dict[tuple[str, str], dict] = {}
    por_conv: list[tuple[VConversation, imp.Analise, dict[str, str]]] = []
    for row in db.scalars(select(VConversation).where(VConversation.workspace_id == ws.id, VConversation.vertical == code)):
        c = _conversa(row)
        if not c.msgs:
            continue
        a = imp.analisar(c)
        chaves = {}
        for etapa, texto in (("abertura", a.abertura), ("followup", a.followup), ("primeira_resposta", a.primeira_resposta)):
            if texto:
                k = imp.chave_versao(texto, row.contato)
                u = usos.setdefault((etapa, k), {"texto": texto, "n": 0, "primeiro": a.dia})
                u["n"] += 1
                u["primeiro"] = min(u["primeiro"], a.dia)
                chaves[etapa] = k
        por_conv.append((row, a, chaves))

    existentes = {(m.etapa, m.chave): m for m in db.scalars(select(MessageVersion).where(
        MessageVersion.workspace_id == ws.id, MessageVersion.vertical == code))}
    for (etapa, k), u in usos.items():
        if u["n"] < MIN_USOS:
            continue
        m = existentes.get((etapa, k))
        if m is None:
            m = MessageVersion(workspace_id=ws.id, vertical=code, etapa=etapa, chave=k, versao=0, texto=imp.mascarar(u["texto"])[:4000],
                               origem=FONTE_IMP, primeiro_uso=u["primeiro"])
            db.add(m)
            existentes[(etapa, k)] = m
        else:
            m.primeiro_uso = min(m.primeiro_uso or u["primeiro"], u["primeiro"])
    db.flush()
    por_etapa: dict[str, list[MessageVersion]] = defaultdict(list)
    for m in existentes.values():
        por_etapa[m.etapa].append(m)
    for ms in por_etapa.values():
        for i, m in enumerate(sorted(ms, key=lambda x: (x.primeiro_uso or "9999", x.created_at or datetime.max.replace(tzinfo=timezone.utc))), 1):
            m.versao = i

    ids = [m.id for m in existentes.values()]
    if ids:
        db.execute(delete(MessageStat).where(MessageStat.version_id.in_(ids), MessageStat.fonte == FONTE_IMP))
    stats: dict[tuple, dict] = defaultdict(lambda: defaultdict(int))
    dia: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    hora: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for row, a, chaves in por_conv:
        row.respondeu, row.positivo, row.converteu, row.optout, row.iniciada_por = a.respondeu, a.positivo, a.converteu, a.optout, a.iniciada_por
        ab = existentes.get(("abertura", chaves.get("abertura", "")))
        row.abertura_id = ab.id if ab else None
        for etapa, k in chaves.items():
            m = existentes.get((etapa, k))
            if m is None:
                continue
            s = stats[(m.id, a.dia)]
            s["enviadas"] += 1
            s["respostas"] += int(a.respondeu) if etapa != "primeira_resposta" else 0
            s["positivas"] += int(a.positivo)
            s["conversoes"] += int(a.converteu)
            s["optout"] += int(a.optout)
        d = dia[a.dia]
        if a.iniciada_por == "nos":
            d["conversas_iniciadas"] += 1
            d["respostas"] += int(a.respondeu)
            hora[a.hora][0] += 1
            hora[a.hora][1] += int(a.respondeu)
        else:
            d["conversas_recebidas"] += 1
        d["positivas"] += int(a.positivo)
        d["conversoes"] += int(a.converteu)
        d["optout"] += int(a.optout)
        for msg in row.mensagens or []:
            dm = dia[msg["t"][:10]]
            dm["mensagens_enviadas" if msg["de"] == "nos" else "mensagens_recebidas"] += 1
    for (vid, d), s in stats.items():
        db.add(MessageStat(workspace_id=ws.id, version_id=vid, dia=d, fonte=FONTE_IMP, **s))

    db.execute(delete(MetricReading).where(MetricReading.workspace_id == ws.id, MetricReading.atuacao == K(code),
                                           MetricReading.fonte == FONTE_IMP))
    for d, s in dia.items():
        for met in DIARIAS:
            if s.get(met):
                db.add(MetricReading(workspace_id=ws.id, atuacao=K(code), metrica=met, dia=d, valor=float(s[met]), fonte=FONTE_IMP))
        ini = s.get("conversas_iniciadas", 0)
        for met, num in (("taxa_resposta", "respostas"), ("taxa_optout", "optout")):
            if ini:
                db.add(MetricReading(workspace_id=ws.id, atuacao=K(code), metrica=met, dia=d, valor=round(s.get(num, 0) / ini, 4), fonte=FONTE_IMP))
        tot = ini + s.get("conversas_recebidas", 0)
        for met, num in (("taxa_positiva", "positivas"), ("taxa_conversao", "conversoes")):
            if tot:
                db.add(MetricReading(workspace_id=ws.id, atuacao=K(code), metrica=met, dia=d, valor=round(s.get(num, 0) / tot, 4), fonte=FONTE_IMP))
        if s.get("conversoes"):
            db.add(MetricReading(workspace_id=ws.id, atuacao=K(code), metrica="reunioes", dia=d, valor=float(s["conversoes"]), fonte=FONTE_IMP))
    db.flush()
    novos = _aprender(db, ws, code, hora, por)
    return {"conversas": len(por_conv), "versoes": sum(1 for u in usos.values() if u["n"] >= MIN_USOS), "dias": len(dia),
            "aprendizados": novos}


def _aprender(db: Db, ws: Workspace, code: str, hora: dict[int, list[int]], por: str) -> int:
    """Aprendizado sempre com taxa por versão. Os gerados pela importação anterior são arquivados e refeitos."""
    for l in db.scalars(select(Learning).where(Learning.workspace_id == ws.id, Learning.atuacao == K(code), Learning.fonte == FONTE_IMP)):
        l.status = "arquivado"
    n = 0
    rel = versoes(db, ws, code)
    for etapa, itens in rel.items():
        if etapa == "primeira_resposta":
            continue
        grandes = [x for x in itens if x["enviadas"] >= MIN_AMOSTRA]
        tot_env = sum(x["enviadas"] for x in itens)
        media = taxa(sum(x["respostas"] for x in itens), tot_env) or 0
        for x in grandes:
            ev = {"versao": x["versao"], "etapa": etapa, "enviadas": x["enviadas"], "taxa_resposta": x["taxa_resposta"],
                  "taxa_positiva": x["taxa_positiva"], "taxa_conversao": x["taxa_conversao"], "taxa_optout": x["taxa_optout"],
                  "media_etapa": media, "delta_anterior": x.get("delta_resposta")}
            tr = x["taxa_resposta"] or 0
            if ex.PROIBIDO.search(imp.norm(x["texto"])):
                tipo = "mensagem_proibida"
            elif tr >= max(0.05, media * 1.25):
                tipo = "mensagem_vencedora"
            elif tr <= media * 0.5 or (x["taxa_optout"] or 0) >= 0.05:
                tipo = "mensagem_fraca"
            else:
                tipo = "observacao"
            texto = f"{etapa} v{x['versao']}: «{x['texto'][:300]}»"
            n += _upsert_aprendizado(db, ws, code, tipo, texto, ev, por, peso=round(1 + tr * 10, 2))
    base = [(h, e, r) for h, (e, r) in hora.items() if e >= 30]
    if len(base) >= 2:
        melhor = max(base, key=lambda x: x[2] / x[1])
        pior = min(base, key=lambda x: x[2] / x[1])
        texto = f"Horário de abertura: {melhor[0]}h responde mais ({melhor[2] / melhor[1]:.1%}) que {pior[0]}h ({pior[2] / pior[1]:.1%})"
        n += _upsert_aprendizado(db, ws, code, "horario", texto, {"melhor": melhor, "pior": pior}, por)
    db.flush()
    return n


def _upsert_aprendizado(db: Db, ws: Workspace, code: str, tipo: str, texto: str, ev: dict, por: str, peso: float = 1.0) -> int:
    k = ex.chave(tipo, texto)
    row = db.scalar(select(Learning).where(Learning.workspace_id == ws.id, Learning.atuacao == K(code), Learning.chave == k))
    if row:
        row.evidencia, row.peso, row.status = ev, peso, "ativo"
        return 0
    db.add(Learning(workspace_id=ws.id, atuacao=K(code), tipo=tipo, texto=texto[:4000], evidencia=ev, peso=peso, fonte=FONTE_IMP,
                    chave=k, created_by=por))
    return 1


# ------------------------------------------------------------------ relatórios
def versoes(db: Db, ws: Workspace, code: str, desde: str | None = None) -> dict[str, list[dict]]:
    """Versões de mensagem com taxa (resposta, positiva, conversão, SAIR) e a variação contra a versão anterior."""
    q = (select(MessageVersion, func.coalesce(func.sum(MessageStat.enviadas), 0), func.coalesce(func.sum(MessageStat.respostas), 0),
                func.coalesce(func.sum(MessageStat.positivas), 0), func.coalesce(func.sum(MessageStat.conversoes), 0),
                func.coalesce(func.sum(MessageStat.optout), 0), func.min(MessageStat.dia), func.max(MessageStat.dia))
         .outerjoin(MessageStat, (MessageStat.version_id == MessageVersion.id) & ((MessageStat.dia >= desde) if desde else true()))
         .where(MessageVersion.workspace_id == ws.id, MessageVersion.vertical == code)
         .group_by(MessageVersion.id).order_by(MessageVersion.etapa, MessageVersion.versao))
    out: dict[str, list[dict]] = defaultdict(list)
    for m, env, resp, pos, conv, opt, d0, d1 in db.execute(q):
        out[m.etapa].append({"id": str(m.id), "versao": m.versao, "texto": m.texto, "status": m.status, "origem": m.origem,
                             "primeiro_uso": m.primeiro_uso, "de": d0, "ate": d1, "enviadas": int(env), "respostas": int(resp),
                             "positivas": int(pos), "conversoes": int(conv), "optout": int(opt),
                             "taxa_resposta": taxa(resp, env), "taxa_positiva": taxa(pos, env), "taxa_conversao": taxa(conv, env),
                             "taxa_optout": taxa(opt, env)})
    for itens in out.values():
        ant = None
        for x in itens:
            if ant is not None and x["taxa_resposta"] is not None and ant["taxa_resposta"] is not None:
                x["delta_resposta"] = round(x["taxa_resposta"] - ant["taxa_resposta"], 4)
                x["delta_conversao"] = round((x["taxa_conversao"] or 0) - (ant["taxa_conversao"] or 0), 4)
            if x["enviadas"]:
                ant = x
    return dict(out)


def metricas(db: Db, ws: Workspace, v: Vertical, dias: int = 90) -> dict:
    desde = (datetime.now(timezone.utc) - timedelta(days=dias)).strftime("%Y-%m-%d")
    serie: dict[str, dict[str, float]] = defaultdict(dict)
    for r in db.scalars(select(MetricReading).where(MetricReading.workspace_id == ws.id, MetricReading.atuacao == K(v.code),
                                                    MetricReading.dia >= desde).order_by(MetricReading.dia)):
        atual = serie[r.dia].get(r.metrica)
        serie[r.dia][r.metrica] = r.valor if (atual is None or r.fonte == "planilha") else atual
    def soma(m: str, ultimos: int) -> float:
        corte = (datetime.now(timezone.utc) - timedelta(days=ultimos)).strftime("%Y-%m-%d")
        return sum(x.get(m, 0) for d, x in serie.items() if d >= corte)
    tot = {}
    for janela in (7, 30, dias):
        ini, rec = soma("conversas_iniciadas", janela), soma("conversas_recebidas", janela)
        extras = {m for x in serie.values() for m in x if not m.startswith("taxa")}
        t = {m: soma(m, janela) for m in {"conversas_iniciadas", "conversas_recebidas", "respostas", "positivas", "conversoes",
                                          "optout", "mensagens_enviadas", "mensagens_recebidas", "reunioes", "disparos", "ligacoes",
                                          "leads"} | extras}
        t.update(taxa_resposta=taxa(t["respostas"], ini), taxa_optout=taxa(t["optout"], ini),
                 taxa_positiva=taxa(t["positivas"], ini + rec), taxa_conversao=taxa(t["conversoes"], ini + rec))
        tot[f"{janela}d"] = t
    hist = db.execute(select(func.count(VConversation.id), func.min(VConversation.inicio), func.max(VConversation.ultima))
                      .where(VConversation.workspace_id == ws.id, VConversation.vertical == v.code)).one()
    atu = []
    for aid in v.atuacoes or []:
        a = POR_ID.get(aid)
        if a:
            pl = ex.placar(db, ws, aid)
            atu.append({"id": aid, "nome": a["nome"], "modo": ex.modo(db, ws, aid),
                        "metas_ok": sum(1 for x in pl if x["status"] == "ok"), "metas_fora": sum(1 for x in pl if x["status"] == "fora"),
                        "leituras": {x["metrica"]: x["valor"] for x in pl if x["valor"] is not None}})
    return {"serie": [{"dia": d, **x} for d, x in sorted(serie.items())], "totais": tot, "atuacoes": atu,
            "historico": {"conversas": hist[0], "de": hist[1].isoformat() if hist[1] else None, "ate": hist[2].isoformat() if hist[2] else None}}


def paises(db: Db, ws: Workspace, v: Vertical, dias: int = 30) -> list[dict]:
    """Um cartão por país: frentes (modo e metas), caixas e as leituras do período (as do sufixo do país, ou as gerais)."""
    desde = (datetime.now(timezone.utc) - timedelta(days=dias)).strftime("%Y-%m-%d")
    lidas: dict[str, float] = defaultdict(float)
    for r in db.scalars(select(MetricReading).where(MetricReading.workspace_id == ws.id, MetricReading.atuacao == K(v.code),
                                                    MetricReading.dia >= desde)):
        lidas[r.metrica] += r.valor
    out = []
    for p in v.paises or []:
        suf = p.get("sufixo") or ""
        if suf:
            m = {k[: -len(suf)]: val for k, val in lidas.items() if k.endswith(suf)}
        else:
            sufixos = {x.get("sufixo") for x in v.paises if x.get("sufixo")}
            m = {k: val for k, val in lidas.items() if not any(k.endswith(s) for s in sufixos) and not k.startswith("taxa")}
        base = m.get("disparos") or m.get("conversas_iniciadas") or 0
        atu = []
        for aid in p.get("atuacoes") or []:
            a = POR_ID.get(aid)
            if a:
                pl = ex.placar(db, ws, aid)
                atu.append({"id": aid, "nome": a["nome"], "modo": ex.modo(db, ws, aid),
                            "metas_ok": sum(1 for x in pl if x["status"] == "ok"), "metas_fora": sum(1 for x in pl if x["status"] == "fora")})
        out.append({**p, "frentes": atu, "metricas": dict(sorted(m.items())), "dias": dias,
                    "taxa_resposta": taxa(m.get("respostas", 0), base), "taxa_reuniao": taxa(m.get("reunioes", 0), base),
                    "compartilha_leituras_com": [x["codigo"] for x in v.paises if suf and x.get("sufixo") == suf and x["codigo"] != p["codigo"]]})
    return out


def contexto(db: Db, ws: Workspace, v: Vertical) -> dict:
    """Leitura completa da vertical para a IA, sem contato, telefone ou e-mail."""
    rot = rotina_atual(db, ws, v.code)
    mets = metricas(db, ws, v, 60)
    vs = versoes(db, ws, v.code)
    return {
        "vertical": {"code": v.code, "nome": v.nome, "produto": v.produto, "icp": v.icp, "atuacoes": v.atuacoes,
                     "marcas": v.marcas, "radar_produto": v.radar_produto},
        "metas": ex.placar(db, ws, K(v.code)),
        "metricas": {"totais": mets["totais"], "ultimos_dias": mets["serie"][-14:], "atuacoes": mets["atuacoes"]},
        "versoes": {e: sorted(x, key=lambda y: -(y["enviadas"] or 0))[:12] for e, x in vs.items()},
        "aprendizados": [{"tipo": l.tipo, "texto": l.texto, "evidencia": l.evidencia} for l in
                         ex.aprendizados(db, ws, K(v.code), 40)] + [{"tipo": l.tipo, "texto": l.texto, "atuacao": aid}
                         for aid in (v.atuacoes or [])[:6] for l in ex.aprendizados(db, ws, aid, 8)],
        "rotina": {"versao": rot.versao, "texto": rot.texto[:24000]} if rot else None,
        "planos": {aid: {"versao": p.versao, "tarefas": p.tarefas} for aid in v.atuacoes or [] if (p := ex.plano_ativo(db, ws, aid))},
        "tetos": {aid: POR_ID[aid]["tetos"] for aid in v.atuacoes or [] if aid in POR_ID},
        "ias": {p: {"versao": x[0].versao, "motor": x[0].motor, "modelo": x[0].modelo, "prompt": x[0].prompt[:3000]}
                for p, x in ias(db, ws, v.code).items() if x},
        "instrucoes_do_dono": [i.texto for i in db.scalars(select(Instruction).where(
            Instruction.workspace_id == ws.id, (Instruction.vertical == v.code) | Instruction.vertical.is_(None),
            Instruction.status != "descartada").order_by(Instruction.created_at.desc()).limit(30))],
    }


def chave_hash(*p: str) -> str:
    return hashlib.sha256("|".join(p).encode()).hexdigest()
