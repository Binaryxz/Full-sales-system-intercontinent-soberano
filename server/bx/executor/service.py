"""Executor: heartbeat → tarefas do plano ativo → Binary plat / plataforma / legado / Opus.

Regras que não dependem de configuração:
- integração `executor` do workspace em off → nada roda; dry_run → tarefas internas (R0, plataforma) rodam, nada
  vai para a Binary plat e nada entra na outbox; on → executa. Kill switch do workspace, da integração `executor`
  ou da atuação (`exec:<atuação>`) desliga na hora.
- tudo que toca o mundo (mensagem, ligação, nota, post) entra na outbox como `aguardando_aprovacao`. Quem entrega é
  `chatwoot_vivo.despachar`, só o que uma pessoa aprovou depois de ligar o envio, conferindo a conversa na hora.
- falha da IA não libera nada: o item fica sem rascunho e a execução registra o erro.
- texto com promessa falsa ("vimos seu interesse", "você pediu"…) é descartado mesmo que a IA escreva.
- plano novo só com tipo conhecido, executor certo e quantidade ≤ teto da atuação.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as Db

from bx.auth.core import audit
from bx.db.models import (ActuationPlan, ExecAction, Goal, IntegrationSetting, KillSwitchRow, Learning, MetricReading,
                          ScanSnapshot, TaskRun, Workspace)
from bx.executor.atuacoes import POR_ID, TIPOS, do_workspace
from bx.executor.binaryplat import BinaryPlatErro, mascarar, governar

INTEGRACAO = "executor"
PROIBIDO = re.compile(r"vimos (o )?seu interesse|recebemos (a )?sua solicita|voce (nos )?pediu|seu cadastro|"
                      r"voce se cadastrou|demonstrou interesse|you (have )?requested|you signed up", re.I)
ABERTOS = ("rascunho", "aguardando_aprovacao", "aprovado", "em_envio")


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", t).strip()


def chave(tipo: str, texto: str) -> str:
    return hashlib.sha256(f"{tipo}|{_norm(texto)}".encode()).hexdigest()


# ------------------------------------------------------------------ modo e configuração
def setting(db: Db, ws: Workspace) -> IntegrationSetting:
    row = db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id,
                                                     IntegrationSetting.integration == INTEGRACAO))
    if row is None:
        row = IntegrationSetting(workspace_id=ws.id, integration=INTEGRACAO, mode="off", config={})
        db.add(row)
        db.flush()
    return row


def config(db: Db, ws: Workspace) -> dict:
    return {"autonomia_claude": "propor", "rag": {}, **(setting(db, ws).config or {})}


def salvar_config(db: Db, ws: Workspace, **kw) -> dict:
    row = setting(db, ws)
    row.config = {**(row.config or {}), **kw}
    return config(db, ws)


def modo(db: Db, ws: Workspace, atuacao: str | None = None) -> str:
    alvos = [INTEGRACAO] + ([f"exec:{atuacao}"] if atuacao else [])
    killed = db.scalar(select(KillSwitchRow.id).where(
        KillSwitchRow.workspace_id == ws.id, KillSwitchRow.released_at.is_(None),
        (KillSwitchRow.scope == "workspace") | ((KillSwitchRow.scope == "integration") & KillSwitchRow.value.in_(alvos))))
    if killed:
        return "off"
    m = setting(db, ws).mode
    return "dry_run" if m == "shadow" else ("on" if m in ("on", "canary", "allowlist") else m)


# ------------------------------------------------------------------ semente (metas, plano v1, aprendizados)
def semear(db: Db, ws: Workspace, actor: str = "seed") -> dict:
    """Idempotente: cria o que falta, nunca sobrescreve o que alguém mudou."""
    from bx.routines.catalog import ROTINAS
    rot = {r["id"]: r for r in ROTINAS}
    n = {"metas": 0, "planos": 0, "aprendizados": 0}
    for a in do_workspace(ws.slug):
        for g in a["metas"]:
            if not db.scalar(select(Goal.id).where(Goal.workspace_id == ws.id, Goal.atuacao == a["id"],
                                                   Goal.metrica == g["metrica"], Goal.periodo == g["periodo"])):
                db.add(Goal(workspace_id=ws.id, atuacao=a["id"], updated_by=actor, **g))
                n["metas"] += 1
        if not db.scalar(select(ActuationPlan.id).where(ActuationPlan.workspace_id == ws.id, ActuationPlan.atuacao == a["id"])):
            db.add(ActuationPlan(workspace_id=ws.id, atuacao=a["id"], versao=1, status="ativo", tarefas=a["tarefas"],
                                 racional="Plano inicial: rotina estabelecida nos repositórios " + ", ".join(a["repos"]),
                                 autor=actor, autor_tipo="seed", decidido_por=actor, decidido_em=datetime.now(timezone.utc)))
            n["planos"] += 1
        else:
            n["planos"] += _atualizar_plano_seed(db, ws, a, actor)
        for rid in a.get("rotinas", []):
            r = rot.get(rid)
            if not r:
                continue
            for tipo, campo in (("regra_dono", "regras_dono"), ("funcionou", "funcionou"), ("falhou", "falhou"), ("trava", "travas")):
                for texto in r.get(campo, []):
                    n["aprendizados"] += aprender(db, ws, a["id"], tipo, texto, {"rotina": rid}, f"repositório: {r['origem']}", actor)
    db.flush()
    return n


def _atualizar_plano_seed(db: Db, ws: Workspace, a: dict, actor: str) -> int:
    """A rotina do código mudou: se ninguém mexeu no plano, a versão nova entra; se alguém mexeu, vira proposta."""
    p = plano_ativo(db, ws, a["id"])
    if p is None or p.tarefas == a["tarefas"]:
        return 0
    if any(x.tarefas == a["tarefas"] for x in db.scalars(select(ActuationPlan).where(
            ActuationPlan.workspace_id == ws.id, ActuationPlan.atuacao == a["id"], ActuationPlan.status != "substituido"))):
        return 0
    seed = p.autor_tipo == "seed"
    novo = propor(db, ws, a["id"], json.loads(json.dumps(a["tarefas"])), "Rotina corrigida para seguir a operação original: caixas, horários e quantidades.",
                  actor, "seed")
    if seed:
        decidir(db, ws, novo, True, actor, "plano inicial sem edição de ninguém: atualizado para a rotina original")
    return 1


def aprender(db: Db, ws: Workspace, atuacao: str, tipo: str, texto: str, evidencia: dict, fonte: str, actor: str,
             peso: float = 1.0) -> int:
    """Grava ou atualiza (evidência e peso) um aprendizado. Devolve 1 se criou."""
    k = chave(tipo, texto)
    row = db.scalar(select(Learning).where(Learning.workspace_id == ws.id, Learning.atuacao == atuacao, Learning.chave == k))
    if row:
        row.evidencia, row.peso = evidencia, peso
        return 0
    db.add(Learning(workspace_id=ws.id, atuacao=atuacao, tipo=tipo, texto=texto[:4000], evidencia=evidencia, peso=peso,
                    fonte=fonte[:300], chave=k, created_by=actor))
    return 1


def aprendizados(db: Db, ws: Workspace, atuacao: str, limite: int = 80) -> list[Learning]:
    return list(db.scalars(select(Learning).where(Learning.workspace_id == ws.id, Learning.atuacao == atuacao,
                                                  Learning.status == "ativo").order_by(Learning.peso.desc(), Learning.created_at)
                           .limit(limite)))


# ------------------------------------------------------------------ planos
def plano_ativo(db: Db, ws: Workspace, atuacao: str) -> ActuationPlan | None:
    return db.scalar(select(ActuationPlan).where(ActuationPlan.workspace_id == ws.id, ActuationPlan.atuacao == atuacao,
                                                 ActuationPlan.status == "ativo").order_by(ActuationPlan.versao.desc()).limit(1))


_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_DIAS = re.compile(r"^[1-7](-[1-7])?(,[1-7](-[1-7])?)*$")


def validar(atuacao: str, tarefas: list) -> list[str]:
    a = POR_ID.get(atuacao)
    if a is None:
        return [f"atuação desconhecida: {atuacao}"]
    erros, ids = [], set()
    if not isinstance(tarefas, list) or not tarefas or len(tarefas) > 30:
        return ["tarefas: lista com 1 a 30 itens"]
    for i, t in enumerate(tarefas):
        p = f"tarefa {i + 1} ({t.get('id') if isinstance(t, dict) else '?'})"
        if not isinstance(t, dict):
            erros.append(f"{p}: precisa ser objeto")
            continue
        tid, tipo = str(t.get("id") or ""), t.get("tipo")
        if not re.fullmatch(r"[a-z0-9_]{2,40}", tid) or tid in ids:
            erros.append(f"{p}: id inválido ou repetido")
        ids.add(tid)
        if tipo not in TIPOS:
            erros.append(f"{p}: tipo desconhecido {tipo!r}; válidos: {', '.join(TIPOS)}")
            continue
        if t.get("executor", TIPOS[tipo]["executor"]) != TIPOS[tipo]["executor"]:
            erros.append(f"{p}: {tipo} é executado por {TIPOS[tipo]['executor']} (vídeo só pela sessão Opus)")
        q = t.get("quantidade")
        if q is not None:
            if not isinstance(q, int) or q < 0:
                erros.append(f"{p}: quantidade precisa ser inteiro ≥ 0")
            elif tipo in a["tetos"] and q > a["tetos"][tipo]:
                erros.append(f"{p}: quantidade {q} passa do teto {a['tetos'][tipo]} desta atuação")
        ag = t.get("agenda") or {}
        if not _DIAS.match(str(ag.get("dias", ""))):
            erros.append(f"{p}: agenda.dias como '1-5' (seg=1)")
        hs, iv = ag.get("horarios"), ag.get("intervalo_min")
        if bool(hs) == bool(iv):
            erros.append(f"{p}: agenda com horarios OU intervalo_min+janela")
        if hs and (not isinstance(hs, list) or len(hs) > 24 or not all(_HHMM.match(str(h)) for h in hs)):
            erros.append(f"{p}: horarios no formato HH:MM")
        if iv:
            jan = str(ag.get("janela") or "")
            if not isinstance(iv, int) or iv < 15 or iv > 1440:
                erros.append(f"{p}: intervalo_min entre 15 e 1440")
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d", jan):
                erros.append(f"{p}: janela HH:MM-HH:MM")
        if tipo in ("gerar_pautas", "video_opus") and isinstance(t.get("params", {}).get("marcas"), dict):
            if sum(int(v) for v in t["params"]["marcas"].values()) > a["tetos"].get(tipo, 0):
                erros.append(f"{p}: soma por marca passa do teto {a['tetos'].get(tipo)}")
    return erros


def propor(db: Db, ws: Workspace, atuacao: str, tarefas: list, racional: str, autor: str, autor_tipo: str) -> ActuationPlan:
    erros = validar(atuacao, tarefas)
    if erros:
        raise ValueError("; ".join(erros))
    for t in tarefas:
        t.setdefault("executor", TIPOS[t["tipo"]]["executor"])
        t.setdefault("params", {})
        t.setdefault("ativa", True)
    ultima = db.scalar(select(func.max(ActuationPlan.versao)).where(ActuationPlan.workspace_id == ws.id,
                                                                    ActuationPlan.atuacao == atuacao)) or 0
    p = ActuationPlan(workspace_id=ws.id, atuacao=atuacao, versao=ultima + 1, status="proposto", tarefas=tarefas,
                      racional=racional[:8000], autor=autor, autor_tipo=autor_tipo)
    db.add(p)
    db.flush()
    audit(db, autor, "executor.plano_proposto", workspace_id=ws.id, target=f"{atuacao} v{p.versao}", detail={"autor_tipo": autor_tipo})
    if autor_tipo == "claude" and config(db, ws)["autonomia_claude"] == "aplicar":
        decidir(db, ws, p, True, "autonomia:aplicar", "dentro dos tetos; aplicado automaticamente pela configuração")
    return p


def decidir(db: Db, ws: Workspace, p: ActuationPlan, aprovar: bool, por: str, motivo: str | None) -> ActuationPlan:
    if p.status != "proposto":
        raise ValueError(f"plano está {p.status}")
    agora = datetime.now(timezone.utc)
    if aprovar:
        for velho in db.scalars(select(ActuationPlan).where(ActuationPlan.workspace_id == ws.id,
                                                            ActuationPlan.atuacao == p.atuacao, ActuationPlan.status == "ativo")):
            velho.status = "substituido"
        p.status = "ativo"
    else:
        p.status = "rejeitado"
    p.decidido_por, p.decidido_em, p.motivo_decisao = por, agora, motivo
    audit(db, por, "executor.plano_" + ("aprovado" if aprovar else "rejeitado"), workspace_id=ws.id,
          target=f"{p.atuacao} v{p.versao}", detail={"motivo": motivo})
    return p


# ------------------------------------------------------------------ agenda
def _dias(spec: str) -> set[int]:
    out = set()
    for parte in spec.split(","):
        a, _, b = parte.partition("-")
        out.update(range(int(a), int(b or a) + 1))
    return out


def devido(agenda: dict, agora: datetime, fuso: str, tolerancia_min: int = 30) -> str | None:
    """Slot da tarefa se ela está devida agora (até `tolerancia_min` depois do horário), senão None."""
    local = agora.astimezone(ZoneInfo(fuso))
    if local.isoweekday() not in _dias(str(agenda.get("dias", "1-7"))):
        return None
    hoje = local.strftime("%Y-%m-%d")

    def hm(s: str) -> datetime:
        h, m = map(int, s.split(":"))
        return local.replace(hour=h, minute=m, second=0, microsecond=0)
    for h in agenda.get("horarios") or []:
        if timedelta(0) <= local - hm(h) < timedelta(minutes=tolerancia_min):
            return f"{hoje}T{h}"
    iv = agenda.get("intervalo_min")
    if iv:
        ini, fim = (hm(x) for x in agenda["janela"].split("-"))
        if ini <= local <= fim:
            k = int((local - ini).total_seconds() // 60 // iv)
            slot = ini + timedelta(minutes=k * iv)
            if local - slot < timedelta(minutes=tolerancia_min):
                return f"{hoje}T{slot:%H:%M}"
    return None


# ------------------------------------------------------------------ dados do scanner por atuação
def _snap(db: Db, ws: Workspace) -> ScanSnapshot | None:
    return db.scalar(select(ScanSnapshot).where(ScanSnapshot.workspace_id == ws.id)
                     .order_by(ScanSnapshot.generated_at.desc(), ScanSnapshot.id.desc()).limit(1))


def _escopo(a: dict, s: ScanSnapshot | None) -> tuple[set[int], list[dict]]:
    esc = a.get("escopo_scanner")
    if not esc or s is None:
        return set(), []
    caixas = [i for i in s.summary.get("inboxes", []) if i.get("account_id") in esc["contas"] and i.get("channel") in esc["canais"]]
    return {i["id"] for i in caixas}, caixas


def conversas_do_escopo(a: dict, s: ScanSnapshot | None) -> list[dict]:
    ids, _ = _escopo(a, s)
    return [c for c in (s.conversations if s else []) if c.get("inbox_id") in ids]


def _dia_local(a: dict, quando: datetime) -> str:
    return quando.astimezone(ZoneInfo(a["fuso"])).strftime("%Y-%m-%d")


_CNPJ = re.compile(r"\d{2}\.?\s*\d{3}\.?\s*\d{3}\s*/?\s*\d{4}\s*-?\s*\d{2}")
_MAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def _minutas(convs: list[dict], fim: float) -> int:
    """Escritórios que mandaram, eles mesmos, CNPJ e e-mail nas últimas 24 h (meta da Core: 3 por dia)."""
    n = 0
    for cv in convs:
        t = " ".join(m.get("texto") or "" for m in cv.get("historico") or [] if m.get("de") == "contato" and fim - (m.get("t") or 0) <= 86400)
        n += bool(_CNPJ.search(t) and _MAIL.search(t))
    return n


def medidas_scanner(a: dict, s: ScanSnapshot | None) -> dict[str, float]:
    ids, caixas = _escopo(a, s)
    if not caixas:
        return {}
    soma = lambda k: sum((i.get("janela") or {}).get(k) or 0 for i in caixas)
    dias = max(s.window_days, 1)
    out_ini, msgs_out = soma("outbound_iniciadas"), soma("msgs_out")
    m = {"esperando_resposta": soma("sem_resposta_nossa"), "disparos": round(out_ini / dias, 1), "lidos": round(soma("out_read") / dias, 1)}
    if msgs_out:
        m["taxa_falha"] = round(soma("out_failed") / msgs_out, 4)
    # taxas sobre o que NÓS iniciamos: pelas aberturas (envios → resposta/SAIR/reclamação); sem aberturas, pelas caixas
    ab = [o for o in s.summary.get("openings", []) if o.get("inbox_id") in ids]
    env = sum(o.get("enviadas") or 0 for o in ab)
    if env and env >= 0.5 * out_ini:
        for k, campo in (("taxa_resposta_humana", "resposta_humana"), ("taxa_optout", "optout"), ("taxa_reclamacao", "reclamacao")):
            m[k] = round(sum(o.get(campo) or 0 for o in ab) / env, 4)
    elif out_ini:
        for k, campo in (("taxa_optout", "conversas_optout"), ("taxa_reclamacao", "conversas_reclamacao")):
            m[k] = round(soma(campo) / out_ini, 4)
    if a["id"] == "core_outbound":
        m["minutas"] = _minutas(conversas_do_escopo(a, s), s.generated_at.timestamp())
    tempos = [(i.get("primeira_resposta_mediana_min"), (i.get("janela") or {}).get("conversas_ativas") or 0) for i in caixas]
    tempos = [(t, n) for t, n in tempos if t is not None and n]
    if tempos:
        m["primeira_resposta_min"] = round(sum(t * n for t, n in tempos) / sum(n for _, n in tempos), 1)
    contas = {str(c) for c in a["escopo_scanner"]["contas"]}
    calls = {}
    for cid, d in (s.summary.get("calls") or {}).items():
        if cid in contas:
            for k, v in d.items():
                calls[k] = calls.get(k, 0) + v
    if a["id"] == "voz_ligacoes":
        m = {"ligacoes_feitas": round(calls.get("ligacao-feita", 0) / dias, 2),
             "ligacoes_bloqueadas": round(calls.get("ligacao-bloqueada", 0) / dias, 2)}
    return m


def leituras(db: Db, ws: Workspace, atuacao: str, dias: int = 14) -> list[MetricReading]:
    desde = (datetime.now(timezone.utc) - timedelta(days=dias)).strftime("%Y-%m-%d")
    return list(db.scalars(select(MetricReading).where(MetricReading.workspace_id == ws.id, MetricReading.atuacao == atuacao,
                                                       MetricReading.dia >= desde).order_by(MetricReading.dia.desc())))


def registrar_leitura(db: Db, ws: Workspace, atuacao: str, metrica: str, dia: str, valor: float, fonte: str) -> None:
    row = db.scalar(select(MetricReading).where(MetricReading.workspace_id == ws.id, MetricReading.atuacao == atuacao,
                                                MetricReading.metrica == metrica, MetricReading.dia == dia, MetricReading.fonte == fonte))
    if row:
        row.valor = valor
    else:
        db.add(MetricReading(workspace_id=ws.id, atuacao=atuacao, metrica=metrica, dia=dia, valor=valor, fonte=fonte))


def placar(db: Db, ws: Workspace, atuacao: str) -> list[dict]:
    """Cada meta com a leitura mais recente (legado/execução vencem scanner no mesmo dia) e o status."""
    ult: dict[str, MetricReading] = {}
    for r in leituras(db, ws, atuacao):
        atual = ult.get(r.metrica)
        if atual is None or (r.dia > atual.dia) or (r.dia == atual.dia and atual.fonte == "scanner"):
            ult[r.metrica] = r
    out = []
    for g in db.scalars(select(Goal).where(Goal.workspace_id == ws.id, Goal.atuacao == atuacao).order_by(Goal.metrica)):
        r = ult.get(g.metrica)
        st = "sem_dado" if r is None else ("ok" if (r.valor >= g.alvo if g.direcao == "min" else r.valor <= g.alvo) else "fora")
        out.append({"id": str(g.id), "metrica": g.metrica, "periodo": g.periodo, "alvo": g.alvo, "direcao": g.direcao,
                    "unidade": g.unidade, "ativo": g.ativo, "origem": g.origem, "nota": g.nota,
                    "valor": r.valor if r else None, "dia": r.dia if r else None, "fonte": r.fonte if r else None,
                    "status": st if g.ativo else "inativa"})
    return out


# ------------------------------------------------------------------ handlers
class Ctx:
    def __init__(self, db: Db, ws: Workspace, a: dict, tarefa: dict, run: TaskRun, modo: str, plat, agora: datetime):
        modelo = (config(db, ws).get("modelos", {}).get(a["id"]) or {}).get("modelo")   # IA trocada pelo dono (IA Geral)
        if plat is not None and modelo and hasattr(plat, "__dataclass_fields__"):
            import dataclasses
            plat = dataclasses.replace(plat, model=modelo)
        self.db, self.ws, self.a, self.t, self.run, self.modo, self.plat, self.agora = db, ws, a, tarefa, run, modo, plat, agora
        self.p = tarefa.get("params") or {}
        self.qtd = tarefa.get("quantidade")


def _medir(c: Ctx) -> tuple[str, dict]:
    s = _snap(c.db, c.ws)
    m = medidas_scanner(c.a, s)
    if s is None:
        return "executada", {"aviso": "sem varredura do scanner; só relatos do legado entram no placar"}
    dia = _dia_local(c.a, s.generated_at)
    for k, v in m.items():
        registrar_leitura(c.db, c.ws, c.a["id"], k, dia, v, "scanner")
    c.db.flush()
    pl = placar(c.db, c.ws, c.a["id"])
    return "executada", {"medidas": m, "varredura": s.generated_at.isoformat(), "fora_da_meta": [x["metrica"] for x in pl if x["status"] == "fora"]}


def _aprender_scanner(c: Ctx) -> tuple[str, dict]:
    s = _snap(c.db, c.ws)
    ids, _ = _escopo(c.a, s)
    if not ids:
        return "executada", {"aviso": "sem varredura ou sem caixas no escopo"}
    novos, vistos = 0, 0
    for o in s.summary.get("openings", []):
        if o.get("inbox_id") not in ids or (o.get("enviadas") or 0) < 30:
            continue
        vistos += 1
        ev = {k: o.get(k) for k in ("inbox", "enviadas", "taxa_resposta", "taxa_positiva", "taxa_optout", "taxa_reclamacao",
                                    "taxa_falha", "taxa_leitura")} | {"varredura": s.generated_at.isoformat()}
        texto = o["abertura"]
        if PROIBIDO.search(_norm(texto)) or (o.get("taxa_reclamacao") or 0) >= 0.01:
            tipo, peso = "mensagem_proibida", 10.0
        elif (o.get("taxa_resposta") or 0) >= 0.08:
            tipo, peso = "mensagem_vencedora", round((o.get("taxa_positiva") or 0) * 20 + (o.get("taxa_resposta") or 0) * 10, 2)
        elif (o.get("taxa_resposta") or 0) < 0.02:
            tipo, peso = "mensagem_fraca", 0.5
        else:
            continue
        novos += aprender(c.db, c.ws, c.a["id"], tipo, texto, ev, f"scanner {s.generated_at:%Y-%m-%d}", "executor", peso)
    return "executada", {"aberturas_avaliadas": vistos, "aprendizados_novos": novos}


def _texto_aprendizados(c: Ctx) -> str:
    linhas = []
    for l in aprendizados(c.db, c.ws, c.a["id"]):
        ev = l.evidencia or {}
        extra = f" (resposta {ev['taxa_resposta']:.1%}, positiva {ev.get('taxa_positiva') or 0:.1%}, n={ev.get('enviadas')})" \
            if ev.get("taxa_resposta") is not None else ""
        linhas.append(f"- [{l.tipo}] {l.texto}{extra}")
    return f"# Aprendizados · {c.a['nome']}\n" + "\n".join(linhas)


def _rag(c: Ctx) -> tuple[str, dict]:
    texto = _texto_aprendizados(c)
    if c.modo != "on":
        return "simulada", {"enviaria_caracteres": len(texto), "itens": texto.count("\n- ")}
    if c.plat is None:
        return "falhou", {"erro": "BX_BINARY_PLAT_KEY ausente"}
    if getattr(c.plat, "vetada", False):
        return "executada", {"pulada": "os dados deste workspace não vão para a Binary plat (regra do dono)"}
    cid = c.plat.colecao(f"bx-{c.ws.slug}-{c.a['id']}", f"Aprendizados da atuação {c.a['nome']} ({c.ws.slug})")
    c.plat.subir_texto(cid, f"aprendizados-{c.agora:%Y%m%d}.md", texto)
    cfg = config(c.db, c.ws)
    salvar_config(c.db, c.ws, rag={**cfg.get("rag", {}), c.a["id"]: cid})
    return "executada", {"colecao": cid, "caracteres": len(texto)}


ALVOS_VIVOS = ("esperando_nos", "janela_sem_retorno")


def _candidatas(c: Ctx) -> list[dict]:
    """Quem precisa de mensagem. Com o Chatwoot ligado lê as caixas da tarefa agora; sem ele usa a última varredura."""
    from bx.executor import chatwoot_vivo as vivo
    alvo = c.p.get("alvo", "esperando_nos")
    caixas = c.p.get("caixas") or {}
    c.leitura = {"fonte": "varredura"}
    if not caixas and alvo in ALVOS_VIVOS and vivo.ligado(c.db, c.ws):
        # sem caixa fixa na tarefa (e-mail, redes): pergunta ao Chatwoot quais caixas do canal existem agora
        esc = c.a.get("escopo_scanner") or {}
        caixas = vivo.caixas_do_canal(c.ws, esc.get("contas") or [], esc.get("canais") or [])
    if caixas and alvo in ALVOS_VIVOS and vivo.ligado(c.db, c.ws):
        out, fora, erros = [], {}, []
        for conta, ids in caixas.items():
            r = vivo.ler(c.db, c.ws, int(conta), [int(i) for i in ids], alvo, nomes_bloqueados=config(c.db, c.ws).get("nomes_bloqueados"),
                         agora=c.agora.timestamp())
            out += r["conversas"]
            fora = {k: fora.get(k, 0) + v for k, v in r["fora"].items()}
            erros += [r["erro"]] if r["erro"] else []
        c.leitura = {"fonte": "chatwoot ao vivo", "fora": {k: v for k, v in fora.items() if v}, **({"erro": erros[0]} if erros else {})}
    elif alvo == "janela_sem_retorno":
        return []
    else:
        s = _snap(c.db, c.ws)
        convs = conversas_do_escopo(c.a, s)
        ids = {int(i) for v in caixas.values() for i in v}
        corte = (s.generated_at.timestamp() if s else 0) - 86400 * int(c.p.get("dias_min", 0))
        from bx.executor.chatwoot_vivo import BLOQUEIO
        out = []
        for cv in convs:
            if (ids and cv.get("inbox_id") not in ids) or BLOQUEIO & set(cv.get("labels") or []) or (cv.get("classes") or {}).get("optout"):
                continue
            if alvo == "esperando_nos" and cv.get("sem_resposta_nossa"):
                out.append(cv)
            elif alvo == "sem_resposta_deles" and cv.get("iniciada_por") == "nos" and not any(
                    m.get("de") == "contato" for m in cv.get("historico") or []) and (cv.get("ultima_atividade") or 0) <= corte:
                out.append(cv)
    # a pessoa escreveu de novo depois do rascunho: o velho cai e entra um novo
    abertas = {x.destino_ref: x for x in c.db.scalars(select(ExecAction).where(
        ExecAction.workspace_id == c.ws.id, ExecAction.tipo == "mensagem", ExecAction.status.in_(ABERTOS)))}
    livres = []
    for cv in out:
        x = abertas.get(f"chatwoot:{cv['account_id']}/{cv['id']}")
        if x is not None:
            if x.status != "aguardando_aprovacao" or not cv.get("ultima_msg_id") or (x.conteudo or {}).get("ultima_msg_id") == cv["ultima_msg_id"]:
                continue
            x.status, x.resultado = "expirado", {**(x.resultado or {}), "erro": "a conversa andou; saiu um rascunho novo"}
        livres.append(cv)
    livres.sort(key=lambda cv: -(cv.get("ultima_atividade") or 0))
    return livres


AGENDAR = re.compile(r"agendar|agenda|reuniao|marcar|horario|pode ser (as|amanha|hoje)|\bas \d{1,2} ?h|\bcall\b|meeting|schedule|book a")


def _nota_agenda(c: Ctx, cv: dict, hist: str) -> bool:
    """Regra do dono: quem quer agendar gera nota privada COM histórico para quem marca. Vai para a mesma fila."""
    ult = next((m["texto"] for m in reversed(cv.get("historico") or []) if m.get("de") == "contato"), "")
    if not c.p.get("nota_para") or not AGENDAR.search(_norm(ult)):
        return False
    try:
        resumo = c.plat.chat("Escreva uma nota interna em português, 5 a 8 linhas, sem inventar nada: quando e por onde a pessoa entrou, o que quer "
                             "(solução, escopo, prazo, condição falada), por que esfriou, o que disse agora, horários citados. "
                             "O que não estiver na conversa, escreva 'não informado'.", f"Conversa:\n{hist}", 500)
    except (BinaryPlatErro, KeyError, ValueError):
        resumo = "Histórico: não consegui resumir, ler a conversa acima."
    mencao = (c.p["nota_para"] or {}).get(str(cv.get("inbox_id"))) or c.p["nota_para"].get("*")
    c.db.add(ExecAction(workspace_id=c.ws.id, atuacao=c.a["id"], run_id=c.run.id, tipo="nota", risco="R1",
                        destino_ref=f"chatwoot:{cv['account_id']}/{cv['id']}", status="aguardando_aprovacao", expira_em=c.agora + timedelta(hours=48),
                        conteudo={"texto": f"{mencao} pessoa quer agendar, por favor marcar.\n\n{resumo[:1800]}", "contato": cv.get("contato"),
                                  "ultima_do_contato": mascarar(ult)[:300]}))
    return True


def _rascunhar(c: Ctx) -> tuple[str, dict]:
    cands = _candidatas(c)[: c.qtd or 0]
    if c.modo != "on":
        return "simulada", {"candidatas": len(cands), "alvo": c.p.get("alvo"), "leitura": c.leitura}
    if c.plat is None:
        return "falhou", {"erro": "BX_BINARY_PLAT_KEY ausente", "candidatas": len(cands)}
    if not cands:
        return "executada", {"candidatas": 0, "rascunhos": 0, "leitura": c.leitura}
    rag_id = config(c.db, c.ws).get("rag", {}).get(c.a["id"])
    from bx import atendimento as reunioes
    from bx.executor import escrita
    from bx.verticais.service import prompt_do_sdr, rotina_da_atuacao  # o prompt do SDR da vertical (editável na tela) manda
    base = prompt_do_sdr(c.db, c.ws, c.a["id"]) or f"Você escreve a PRÓXIMA mensagem do time comercial ({c.a['nome']})."
    # igual para todas as caixas da atuação: a plat lê uma vez e reaproveita; o que muda por conversa vai no pedido
    system = (base + "\nSiga o roteiro e as regras abaixo. Nunca diga que a pessoa pediu, se cadastrou ou "
              "demonstrou interesse. Uma mensagem curta, uma etapa por vez, no idioma da conversa. Se a pessoa pediu para "
              "sair, responda apenas: NAO_ENVIAR." + reunioes.regra(c.db, c.ws)
              + "\n\n# ROTEIRO\n" + escrita.rotina_curta(rotina_da_atuacao(c.db, c.ws, c.a["id"]))
              + "\n\n# REGRAS E APRENDIZADOS\n" + escrita.regras_curtas(aprendizados(c.db, c.ws, c.a["id"]))
              + "\n\n" + escrita.FIM)
    motivos: dict[str, int] = {}
    feitos, erros, bloqueados, notas = 0, 0, 0, 0
    for cv in cands:
        hist = "\n".join(f"{'NÓS' if m['de'] == 'nos' else 'CONTATO'}: {m.get('texto', '')}" for m in (cv.get("historico") or [])[-12:])
        contexto = ""
        try:
            if rag_id:
                try:
                    contexto = "\n".join(c.plat.buscar(rag_id, hist[-1500:], 4))
                except Exception:   # noqa: BLE001 — a base ajuda, mas sem ela o rascunho sai pela rotina e pelos aprendizados
                    contexto = ""
            ultima = next((m.get("texto", "") for m in reversed(cv.get("historico") or []) if m.get("de") == "contato"), "")
            aviso, motivo = c.p.get("aviso"), None
            if c.p.get("alvo", "esperando_nos") == "esperando_nos" and escrita.assunto_humano(ultima):
                texto, aviso = escrita.resposta_neutra(ultima), "Fala de pagamento, contrato ou jurídico: confira antes de responder."
            else:
                pedido = (f"Contexto recuperado:\n{contexto[:1500]}\n\n" if contexto else "") + f"Conversa:\n{hist}\n\n" + (
                    f"NESTA CAIXA: {c.p['regra']}\n" if c.p.get("regra") else "") + "Objetivo: " + (
                    "responder a última mensagem do contato" if c.p.get("alvo") == "esperando_nos" else
                    "retomar quem parou de responder, com um benefício que ainda não foi dito") + "."
                texto = escrita.limpar(c.plat.chat(system, pedido, 400))
                motivo = escrita.problema(texto, hist, system)
                if motivo:          # uma chance de corrigir; se insistir, não vai para a fila
                    texto = escrita.limpar(c.plat.chat(system, f"{pedido}\n\nSua versão anterior foi recusada porque {motivo}. Escreva outra sem isso.", 400))
                    motivo = escrita.problema(texto, hist, system)
                    if motivo == escrita.AGENDA and c.p.get("alvo", "esperando_nos") == "esperando_nos" and "NAO_ENVIAR" not in texto:
                        texto, motivo, aviso = escrita.resposta_agenda(ultima), None, "Fala de horário: confira a agenda e confirme com a pessoa."
        except (BinaryPlatErro, KeyError, ValueError) as e:
            erros += 1
            c.run.erro = str(e)[:500]
            if erros >= 2 and not feitos:       # IA parada: não segura o executor inteiro esperando conversa por conversa
                break
            continue
        if not texto or "NAO_ENVIAR" in texto or PROIBIDO.search(_norm(texto)) or reunioes.cita_data_antes(c.db, c.ws, texto):
            bloqueados += 1
            continue
        if motivo:
            bloqueados += 1
            motivos[motivo] = motivos.get(motivo, 0) + 1
            continue
        c.db.add(ExecAction(workspace_id=c.ws.id, atuacao=c.a["id"], run_id=c.run.id, tipo="mensagem", risco="R2",
                            destino_ref=f"chatwoot:{cv['account_id']}/{cv['id']}", status="aguardando_aprovacao",
                            expira_em=c.agora + timedelta(hours=20),
                            conteudo={"texto": texto[:2000], "inbox_id": cv["inbox_id"], "alvo": c.p.get("alvo"),
                                      "ultima_msg_id": cv.get("ultima_msg_id"), "aviso": aviso,
                                      "ultima_do_contato": mascarar(next((m["texto"] for m in reversed(cv.get("historico") or [])
                                                                          if m.get("de") == "contato"), ""))[:300],
                                      "contato": cv.get("contato"), "modelo": c.plat.model}))
        feitos += 1
        notas += _nota_agenda(c, cv, hist)
    st = "falhou" if erros and not feitos else "executada"
    return st, {"candidatas": len(cands), "rascunhos": feitos, "erros_ia": erros, "bloqueados_por_regra": bloqueados, **({"motivos": motivos} if motivos else {}), "notas": notas, "leitura": c.leitura}


def _ligacoes(c: Ctx) -> tuple[str, dict]:
    s = _snap(c.db, c.ws)
    convs = conversas_do_escopo(c.a, s)
    fim = {"nao-ligar", "ligacao-feita", "ligacao-em-andamento", "ligacao-bloqueada", "nao_contatar"}
    abertos = set(c.db.scalars(select(ExecAction.destino_ref).where(ExecAction.workspace_id == c.ws.id,
                                                                     ExecAction.tipo == "ligacao", ExecAction.status.in_(ABERTOS))))
    fila = []
    for cv in convs:
        labels = set(cv.get("labels") or [])
        tent = int((cv.get("atributos") or {}).get("ligacao_tentativas") or 0)
        ref = f"chatwoot:{cv['account_id']}/{cv['id']}"
        if labels & fim or tent >= int(c.p.get("max_tentativas", 3)) or ref in abertos:
            continue
        if "ligar" in labels or (cv.get("classes") or {}).get("positivo"):
            fila.append((cv, "etiqueta ligar" if "ligar" in labels else "resposta positiva", tent))
    fila = fila[: c.qtd or 0]
    if c.modo != "on":
        return "simulada", {"na_fila": len(fila)}
    for cv, motivo, tent in fila:
        c.db.add(ExecAction(workspace_id=c.ws.id, atuacao=c.a["id"], run_id=c.run.id, tipo="ligacao", risco="R3",
                            destino_ref=f"chatwoot:{cv['account_id']}/{cv['id']}", status="aguardando_aprovacao",
                            expira_em=c.agora + timedelta(hours=8),
                            conteudo={"motivo": motivo, "tentativa": tent + 1, "perfil": "europa" if cv["account_id"] == 8 else "binary_br",
                                      "contato": cv.get("contato"), "acao_no_aprovar": "colocar etiqueta 'ligar' na conversa"}))
    return "executada", {"na_fila": len(fila)}


def _lista_json(texto: str) -> list[dict]:
    """Pautas em qualquer formato que a IA costuma devolver: lista, objeto solto, vários objetos ou {"pautas": [...]}."""
    dec, i, out = json.JSONDecoder(), 0, []
    while (i := min((p for p in (texto.find("[", i), texto.find("{", i)) if p >= 0), default=-1)) >= 0:
        try:
            v, i = dec.raw_decode(texto, i)
        except ValueError:
            i += 1
            continue
        if isinstance(v, dict) and not v.get("tema"):
            v = next((x for x in v.values() if isinstance(x, list)), [])
        out += [x for x in (v if isinstance(v, list) else [v]) if isinstance(x, dict) and x.get("tema")]
    if not out:
        raise ValueError("a IA não devolveu pautas no formato pedido")
    return out


def _pautas(c: Ctx) -> tuple[str, dict]:
    marcas = c.p.get("marcas") or {}
    if c.modo != "on":
        return "simulada", {"pautas": sum(marcas.values())}
    if c.plat is None:
        return "falhou", {"erro": "BX_BINARY_PLAT_KEY ausente"}
    regras = _texto_aprendizados(c)
    criadas = 0
    for marca, n in marcas.items():
        try:
            pedido = ("Você é editor de conteúdo. Responda só JSON: lista de objetos {tema, gancho, legenda, cta}. "
                      "Nada de promessa de retorno financeiro; fatos verificáveis.\n" + (c.a.get("marcas_regras") or {}).get(marca, "") + "\n" + regras[:6000])
            try:
                itens = _lista_json(c.plat.chat(pedido, f"Marca {marca}: gere {n} pautas para hoje.", 1500))
            except ValueError:   # uma segunda chance, com o formato mostrado
                itens = _lista_json(c.plat.chat(pedido, f'Marca {marca}: gere {n} pautas para hoje. Comece com [ e termine com ], assim: '
                                                '[{"tema": "...", "gancho": "...", "legenda": "...", "cta": "..."}]', 1500))
        except (BinaryPlatErro, ValueError) as e:
            c.run.erro = str(e)[:500]
            continue
        for it in itens[: int(n)]:
            c.db.add(ExecAction(workspace_id=c.ws.id, atuacao=c.a["id"], run_id=c.run.id, tipo="post", risco="R3",
                                destino_ref=f"marca:{marca}", status="aguardando_aprovacao", conteudo={"marca": marca, **it}))
            criadas += 1
    return ("executada" if criadas else "falhou"), {"pautas": criadas}


def _video(c: Ctx) -> tuple[str, dict]:
    return "aguardando_opus", {"marcas": c.p.get("marcas") or {}, "instrucao": "sessão Claude Opus: rodar a fábrica (/play) "
                               "com as pautas aprovadas; Binary IG e produto novo só com o aprovado do dono"}


def _legado(c: Ctx) -> tuple[str, dict]:
    met = c.p.get("metrica")
    dia = _dia_local(c.a, c.agora)
    r = c.db.scalar(select(MetricReading).where(MetricReading.workspace_id == c.ws.id, MetricReading.atuacao == c.a["id"],
                                                MetricReading.metrica == met, MetricReading.dia == dia, MetricReading.fonte != "scanner"))
    if r is None:
        return "aguardando_legado", {"metrica": met, "dia": dia, "esperado_ate": c.qtd, "regra": c.p.get("regra")}
    return "executada", {"metrica": met, "valor": r.valor, "teto": c.qtd, "acima_do_teto": c.qtd is not None and r.valor > c.qtd}


def _enriquecer(c: Ctx) -> tuple[str, dict]:
    from bx.api.prospect import search_factory
    from bx.prospect.service import enriquecer
    r = enriquecer(c.db, c.ws, search_factory, None, limite=c.qtd, vertical=c.p.get("vertical"))
    return ("executada" if r.get("modo") == "on" else "simulada"), r


def _relatorio(c: Ctx) -> tuple[str, dict]:
    pl = placar(c.db, c.ws, c.a["id"])
    fora = [f"{x['metrica']} {x['valor']} (meta {'≥' if x['direcao'] == 'min' else '≤'} {x['alvo']})" for x in pl if x["status"] == "fora"]
    hoje = c.agora - timedelta(hours=24)
    runs = dict(c.db.execute(select(TaskRun.status, func.count()).where(TaskRun.workspace_id == c.ws.id, TaskRun.atuacao == c.a["id"],
                                                                         TaskRun.started_at >= hoje).group_by(TaskRun.status)).all())
    # Os números são escritos aqui, nunca pela IA: sem medição ela repetia a meta como se fosse o resultado.
    def linha(x):
        return f"{x['metrica']} {x['valor']:g} (meta {'≥' if x['direcao'] == 'min' else '≤'} {x['alvo']:g})"
    bateu = [linha(x) for x in pl if x["status"] == "ok"]
    sem = [x["metrica"] for x in pl if x["status"] == "sem_dado"]
    partes = ["Na meta: " + "; ".join(bateu) + "."] if bateu else []
    partes += ["Fora da meta: " + "; ".join(fora) + "."] if fora else []
    partes += ["Sem medição: " + ", ".join(sem) + "."] if sem else []
    base = {"fora_da_meta": fora, "sem_medicao": sem, "execucoes_24h": runs, "texto": "\n".join(partes) or "Nenhuma meta ativa."}
    if c.modo != "on" or c.plat is None or not (bateu or fora):
        return "executada", base   # sem nada medido não há o que analisar
    try:
        acao = c.plat.chat("Analista de operação comercial. Com base só no placar abaixo, escreva UMA frase com a ação mais útil para amanhã. "
                           "Não escreva números nem diga o que bateu ou não.", "\n".join(partes), 120).strip().split("\n")[0]
        if acao and not re.search(r"\d", acao):
            base["texto"] += f"\nPara amanhã: {acao[:300]}"
    except BinaryPlatErro as e:
        c.run.erro = str(e)[:300]
    return "executada", base


HANDLERS = {"medir_metas": _medir, "atualizar_aprendizados": _aprender_scanner, "sincronizar_rag": _rag,
            "rascunhar_respostas": _rascunhar, "fila_ligacoes": _ligacoes, "gerar_pautas": _pautas, "video_opus": _video,
            "verificar_legado": _legado, "enriquecer_prospeccao": _enriquecer, "relatorio_diario": _relatorio}


# ------------------------------------------------------------------ batimento
def executar_tarefa(db: Db, ws: Workspace, a: dict, plano: ActuationPlan, t: dict, slot: str, m: str, plat, agora: datetime) -> TaskRun | None:
    run = TaskRun(workspace_id=ws.id, atuacao=a["id"], tarefa_id=t["id"], tipo=t["tipo"], plano_versao=plano.versao,
                  slot=slot, modo=m, status="pulada", started_at=agora)
    try:
        with db.begin_nested():
            db.add(run)
            db.flush()
    except IntegrityError:
        return None  # outra instância já pegou este slot
    try:
        with db.begin_nested():
            run.status, run.resultado = HANDLERS[t["tipo"]](Ctx(db, ws, a, t, run, m, plat, agora))
    except Exception as e:  # noqa: BLE001 — uma tarefa que falha não derruba as outras
        run.status, run.erro = "falhou", f"{type(e).__name__}: {str(e)[:400]}"
    run.finished_at = datetime.now(timezone.utc)
    return run


AVISO_INTERVALO = timedelta(hours=3)


def _avisar_pendentes(db: Db, ws: Workspace, agora: datetime | None = None) -> bool:
    """Aviso no WhatsApp do dono: só quando entrou item NOVO na fila desde o último aviso, no máximo um a cada 3 h e
    das 9h às 21h. O controle fica no banco: reiniciar o servidor não repete o aviso."""
    from bx import aprovacao_whatsapp
    agora = agora or datetime.now(timezone.utc)
    if not 9 <= agora.astimezone(ZoneInfo("America/Sao_Paulo")).hour < 21:
        return False
    n, novo = db.execute(select(func.count(), func.max(ExecAction.created_at)).where(
        ExecAction.workspace_id == ws.id, ExecAction.status == "aguardando_aprovacao")).one()
    if not n:
        return False
    ult = config(db, ws).get("aviso_fila") or {}
    if ult and (novo.isoformat() <= ult["item"] or agora - datetime.fromisoformat(ult["em"]) < AVISO_INTERVALO):
        return False
    salvar_config(db, ws, aviso_fila={"item": novo.isoformat(), "em": agora.isoformat()})
    db.commit()     # grava antes de mandar: na dúvida, um aviso a menos e nunca vários iguais
    aprovacao_whatsapp.avisar(f"outbox:{ws.slug}", f"{n} envio(s) aguardando sua aprovação",
                              "Mensagens, ligações ou posts preparados pelo executor. Nada sai sem você aprovar.",
                              f"/w/{ws.slug}/executor", ws_slug=ws.slug)
    return True


def tick(db: Db, agora: datetime | None = None, plat_factory=None) -> dict:
    """Uma batida: para cada workspace com o executor ligado, roda as tarefas devidas agora."""
    agora = agora or datetime.now(timezone.utc)
    feitas = 0
    for ws in db.scalars(select(Workspace)):
        if modo(db, ws) == "off":
            continue
        try:
            _avisar_pendentes(db, ws, agora)
        except Exception:   # noqa: BLE001 — aviso nunca para o heartbeat
            pass
        try:
            from bx.executor import chatwoot_vivo
            chatwoot_vivo.despachar(db, ws, agora)
        except Exception as e:   # noqa: BLE001 — a entrega nunca para o heartbeat
            db.rollback()
            print(f"[envio] {ws.slug}: {type(e).__name__}"[:200], flush=True)
        try:
            from bx.api.scanner import talvez_varrer
            talvez_varrer(db, ws, agora)
        except Exception as e:   # noqa: BLE001
            db.rollback()
            print(f"[scanner] {ws.slug}: {type(e).__name__}"[:200], flush=True)
        try:
            from bx import email_zoho
            email_zoho.despachar(db, ws)
        except Exception:   # noqa: BLE001 — e-mail nunca para o heartbeat
            pass
        try:
            from bx.prospect import receita
            receita.talvez_automatico(db, ws)
            receita.talvez_enriquecer(db, ws)
        except Exception:   # noqa: BLE001 — a Receita fora do ar nunca para o heartbeat
            pass
        plat = None
        for a in do_workspace(ws.slug):
            m = modo(db, ws, a["id"])
            p = plano_ativo(db, ws, a["id"])
            if m == "off" or p is None:
                continue
            for t in p.tarefas:
                if not t.get("ativa", True):
                    continue
                slot = devido(t["agenda"], agora, a["fuso"])
                if not slot:
                    continue
                if plat is None and m == "on" and plat_factory:
                    plat = governar(plat_factory(), ws)
                if executar_tarefa(db, ws, a, p, t, slot, m, plat, agora):
                    feitas += 1
                    db.commit()       # aparece na fila já, sem esperar as outras tarefas da rodada
        if modo(db, ws) == "on" and plat_factory:  # instruções do dono (sessão Opus) viram mudanças
            from bx.verticais import orquestrador as orq
            for i in orq.pendentes(db, ws):
                plat = plat or governar(plat_factory(), ws)
                if plat is None:
                    break
                try:
                    with db.begin_nested():
                        orq.processar_instrucao(db, ws, i, plat)
                except Exception as e:  # uma instrução ruim não para o heartbeat
                    i.status = "falhou"  # não repete a cada batida; o dono reprocessa na tela
                    audit(db, "heartbeat", "vertical.instrucao_falhou", workspace_id=ws.id, target=str(i.id), detail={"erro": str(e)[:300]})
        db.commit()
    return {"tarefas": feitas, "em": agora.isoformat()}


# ------------------------------------------------------------------ pacote para a sessão Claude (Opus)
def analise(db: Db, ws: Workspace, dias: int = 7) -> dict:
    """Tudo que a sessão de análise precisa para decidir, sem telefone/e-mail. Conversas não entram, só agregados."""
    desde = datetime.now(timezone.utc) - timedelta(days=dias)
    s = _snap(db, ws)
    cfg = config(db, ws)
    out = {"workspace": ws.slug, "gerado_em": datetime.now(timezone.utc).isoformat(), "modo_executor": modo(db, ws),
           "autonomia_claude": cfg["autonomia_claude"], "varredura": s.generated_at.isoformat() if s else None,
           "tipos_de_tarefa": TIPOS, "como_propor": {
               "rota": f"POST /api/w/{ws.slug}/executor/planos", "corpo": {"atuacao": "id", "racional": "por que, com números",
               "tarefas": "lista completa (substitui o plano): {id, tipo, quantidade, agenda{dias, horarios | intervalo_min+janela}, params}"},
               "regras": "quantidade ≤ tetos; vídeo só tipo video_opus; mensagem proibida nunca; o plano só vale aprovado"},
           "atuacoes": []}
    for a in do_workspace(ws.slug):
        p = plano_ativo(db, ws, a["id"])
        props = db.scalars(select(ActuationPlan).where(ActuationPlan.workspace_id == ws.id, ActuationPlan.atuacao == a["id"],
                                                       ActuationPlan.status == "proposto"))
        runs = db.execute(select(TaskRun.tarefa_id, TaskRun.status, func.count()).where(
            TaskRun.workspace_id == ws.id, TaskRun.atuacao == a["id"], TaskRun.started_at >= desde)
            .group_by(TaskRun.tarefa_id, TaskRun.status)).all()
        erros = db.execute(select(TaskRun.tarefa_id, TaskRun.erro).where(
            TaskRun.workspace_id == ws.id, TaskRun.atuacao == a["id"], TaskRun.erro.is_not(None), TaskRun.started_at >= desde)
            .order_by(TaskRun.started_at.desc()).limit(5)).all()
        outbox = dict(db.execute(select(ExecAction.status, func.count()).where(
            ExecAction.workspace_id == ws.id, ExecAction.atuacao == a["id"], ExecAction.created_at >= desde)
            .group_by(ExecAction.status)).all())
        rejeicoes = [r for (r,) in db.execute(select(ExecAction.motivo).where(
            ExecAction.workspace_id == ws.id, ExecAction.atuacao == a["id"], ExecAction.status == "rejeitado",
            ExecAction.motivo.is_not(None)).order_by(ExecAction.updated_at.desc()).limit(10))]
        resultados = [{"tipo": x.tipo, "resultado": x.resultado} for x in db.scalars(select(ExecAction).where(
            ExecAction.workspace_id == ws.id, ExecAction.atuacao == a["id"], ExecAction.status.in_(("enviado", "falhou")),
            ExecAction.updated_at >= desde).limit(50))]
        opus = [{"run": r.id, "slot": r.slot, "resultado": r.resultado} for r in db.scalars(select(TaskRun).where(
            TaskRun.workspace_id == ws.id, TaskRun.atuacao == a["id"], TaskRun.status == "aguardando_opus")
            .order_by(TaskRun.started_at.desc()).limit(10))]
        ids, _ = _escopo(a, s)
        aberturas = [{k: o.get(k) for k in ("inbox", "abertura", "enviadas", "taxa_resposta", "taxa_positiva", "taxa_optout",
                                            "taxa_reclamacao", "taxa_falha", "taxa_leitura")}
                     for o in (s.summary.get("openings", []) if s else []) if o.get("inbox_id") in ids]
        out["atuacoes"].append({
            "id": a["id"], "nome": a["nome"], "fuso": a["fuso"], "repos": a["repos"], "ferramentas": a["ferramentas"],
            "tetos": a["tetos"], "placar": placar(db, ws, a["id"]),
            "plano_ativo": {"versao": p.versao, "tarefas": p.tarefas, "racional": p.racional} if p else None,
            "propostas_pendentes": [{"id": str(x.id), "versao": x.versao, "autor": x.autor} for x in props],
            "execucoes": [{"tarefa": t, "status": st, "n": n} for t, st, n in runs],
            "erros_recentes": [{"tarefa": t, "erro": e} for t, e in erros],
            "outbox": outbox, "motivos_de_rejeicao": rejeicoes, "resultados_de_envio": resultados,
            "aguardando_opus": opus, "aberturas_scanner": aberturas,
            "aprendizados": [{"tipo": l.tipo, "texto": l.texto, "evidencia": l.evidencia, "peso": l.peso}
                             for l in aprendizados(db, ws, a["id"], 40)],
        })
    return out


def dataset_treino(db: Db, ws: Workspace, atuacao: str) -> list[dict]:
    """Pares para treino (Forja): só o que foi aprovado e enviado, com os aprendizados como sistema. Sem contato."""
    sistema = "\n".join(f"[{l.tipo}] {l.texto}" for l in aprendizados(db, ws, atuacao, 40) if l.tipo != "mensagem_fraca")
    out = []
    for x in db.scalars(select(ExecAction).where(ExecAction.workspace_id == ws.id, ExecAction.atuacao == atuacao,
                                                 ExecAction.tipo == "mensagem", ExecAction.status == "enviado")):
        out.append({"messages": [{"role": "system", "content": sistema},
                                 {"role": "user", "content": mascarar(x.conteudo.get("ultima_do_contato") or "(primeiro contato)")},
                                 {"role": "assistant", "content": mascarar(x.conteudo.get("texto") or "")}],
                    "resultado": x.resultado.get("desfecho")})
    for l in aprendizados(db, ws, atuacao, 200):
        if l.tipo == "mensagem_vencedora":
            out.append({"messages": [{"role": "system", "content": sistema}, {"role": "user", "content": "(primeiro contato)"},
                                     {"role": "assistant", "content": l.texto}], "resultado": l.evidencia})
    return out

