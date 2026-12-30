"""Executor: visão geral, metas, planos (propor/decidir), aprendizados, execuções, outbox, tokens de agente e o pacote
de análise para a sessão Claude. Pessoas entram por cookie; máquinas (sessão Claude, agente legado) por
`Authorization: Bearer bxa_…`, que vale só aqui e só no workspace do token."""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session as Db

from bx.api.deps import current_user
from bx.auth.core import audit, can, role_in
from bx.db.models import ActuationPlan, AgentToken, ExecAction, ExecutorBeat, Goal, Learning, TaskRun, Workspace
from bx.db.session import get_db
from bx.executor import service as S
from bx.executor import tokens as T
from bx.executor.atuacoes import POR_ID, TIPOS, do_workspace
from bx.settings import get_settings

router = APIRouter(prefix="/api")
_plat_factory = None  # testes substituem


@dataclass(frozen=True)
class EScope:
    actor: str
    ws: Workspace
    db: Db
    agente: bool
    role: str | None = None


def escopo(perm: str, agente: str | None = None):
    """Pessoa com `perm` no workspace, ou token de agente do mesmo workspace com a permissão `agente`."""
    def dep(ws_slug: str, request: Request, db: Db = Depends(get_db)) -> EScope:
        ws = db.scalar(select(Workspace).where(Workspace.slug == ws_slug))
        auth = request.headers.get("authorization", "")
        from bx.api.deps import TOKEN_PREFIXO
        if auth.lower().startswith("bearer ") and not auth[7:].strip().startswith(TOKEN_PREFIXO):   # bxk_ = token de pessoa
            r = T.resolver(db, auth[7:].strip())
            if r is None:
                raise HTTPException(401, "token inválido, vencido ou revogado")
            tok, ag = r
            if ws is None or tok.workspace_id != ws.id:
                raise HTTPException(404, "workspace não encontrado")
            if agente is None or agente not in ag.perms:
                raise HTTPException(403, "o token não tem esta permissão")
            return EScope(ag.email, ws, db, True)
        user = current_user(request, db)
        role = role_in(user, ws, db) if ws else None
        if ws is None or role is None:
            raise HTTPException(404, "workspace não encontrado")
        if not can(role, perm):
            raise HTTPException(403, f"seu papel ({role}) não permite {perm}")
        return EScope(user.email, ws, db, False, role)
    return dep


def _garantir(sc: EScope) -> None:
    if not sc.db.scalar(select(ActuationPlan.id).where(ActuationPlan.workspace_id == sc.ws.id).limit(1)):
        S.semear(sc.db, sc.ws, "seed")
        sc.db.commit()


def _plano(p: ActuationPlan) -> dict:
    return {"id": str(p.id), "atuacao": p.atuacao, "versao": p.versao, "status": p.status, "tarefas": p.tarefas,
            "racional": p.racional, "autor": p.autor, "autor_tipo": p.autor_tipo, "decidido_por": p.decidido_por,
            "decidido_em": p.decidido_em.isoformat() if p.decidido_em else None, "motivo_decisao": p.motivo_decisao,
            "criado_em": p.created_at.isoformat()}


def _acao(x: ExecAction) -> dict:
    return {"id": str(x.id), "atuacao": x.atuacao, "tipo": x.tipo, "risco": x.risco, "destino_ref": x.destino_ref,
            "conteudo": x.conteudo, "status": x.status, "decidido_por": x.decidido_por, "motivo": x.motivo,
            "resultado": x.resultado, "expira_em": x.expira_em.isoformat() if x.expira_em else None,
            "criado_em": x.created_at.isoformat()}


def _uuid(v: str) -> uuid.UUID:
    try:
        return uuid.UUID(v)
    except ValueError:
        raise HTTPException(404, "não encontrado")


# ------------------------------------------------------------------ visão geral
@router.get("/w/{ws_slug}/executor")
def visao(sc: EScope = Depends(escopo("executor.read", "executor.read"))):
    _garantir(sc)
    db, ws = sc.db, sc.ws
    beats = list(db.scalars(select(ExecutorBeat).order_by(ExecutorBeat.ultimo.desc()).limit(5)))
    agora = datetime.now(timezone.utc)
    tick = get_settings().executor_tick_s
    s = get_settings()
    configurado = {"BX_BINARY_PLAT_KEY": bool(s.binary_plat_key or __import__("bx.cofre").cofre.get("binary_plat_key")), "BX_CHATWOOT_TOKEN": bool(__import__("bx.cofre").cofre.chatwoot_token()),
                   "BX_BRAVE_KEY": bool(s.brave_key or __import__("bx.cofre").cofre.get("brave_key"))}
    atuacoes = []
    for a in do_workspace(ws.slug):
        p = S.plano_ativo(db, ws, a["id"])
        props = db.scalar(select(func.count()).select_from(ActuationPlan).where(
            ActuationPlan.workspace_id == ws.id, ActuationPlan.atuacao == a["id"], ActuationPlan.status == "proposto"))
        ult = db.scalar(select(TaskRun).where(TaskRun.workspace_id == ws.id, TaskRun.atuacao == a["id"])
                        .order_by(TaskRun.started_at.desc()).limit(1))
        pl = S.placar(db, ws, a["id"])
        atuacoes.append({
            "id": a["id"], "nome": a["nome"], "fuso": a["fuso"], "repos": a["repos"], "ferramentas": a["ferramentas"],
            "credenciais": [c | ({"configurada": configurado.get(c["nome"])} if c["onde"] == "plataforma" else {}) for c in a["credenciais"]],
            "tetos": a["tetos"], "modo": S.modo(db, ws, a["id"]), "plano": _plano(p) if p else None, "propostas": props,
            "ultima_execucao": {"tarefa": ult.tarefa_id, "status": ult.status, "em": ult.started_at.isoformat()} if ult else None,
            "metas_fora": sum(1 for x in pl if x["status"] == "fora"), "metas_ok": sum(1 for x in pl if x["status"] == "ok"),
            "metas_sem_dado": sum(1 for x in pl if x["status"] == "sem_dado")})
    outbox = dict(db.execute(select(ExecAction.status, func.count()).where(ExecAction.workspace_id == ws.id)
                             .group_by(ExecAction.status)).all())
    return {"modo": S.modo(db, ws), "config": S.config(db, ws), "heartbeat_ligado": s.executor_heartbeat, "tick_s": tick,
            "instancias": [{"instancia": b.instancia, "ultimo": b.ultimo.isoformat(), "ticks": b.ticks,
                            "vivo": (agora - b.ultimo).total_seconds() < 3 * tick} for b in beats],
            "tipos": TIPOS, "atuacoes": atuacoes, "outbox": outbox, "binary_plat": {"url": s.binary_plat_url, "modelo": s.binary_plat_model,
                                                                                      "chave_configurada": bool(s.binary_plat_key or __import__("bx.cofre").cofre.get("binary_plat_key"))}}


class ConfigIn(BaseModel):
    autonomia_claude: str | None = Field(None, pattern="^(propor|aplicar)$")
    reunioes_a_partir: str | None = Field(None, pattern=r"^(\d{4}-\d{2}-\d{2})?$")   # vazio remove a regra


@router.put("/w/{ws_slug}/executor/config")
def put_config(body: ConfigIn, sc: EScope = Depends(escopo("executor.write"))):
    kw = {k: v for k, v in body.model_dump().items() if v is not None}
    if not kw:
        raise HTTPException(422, "nada para salvar")
    cfg = S.salvar_config(sc.db, sc.ws, **kw)
    audit(sc.db, sc.actor, "executor.config", workspace_id=sc.ws.id, detail=body.model_dump())
    sc.db.commit()
    return cfg


# ------------------------------------------------------------------ metas
@router.get("/w/{ws_slug}/executor/metas")
def metas(atuacao: str | None = None, sc: EScope = Depends(escopo("executor.read", "executor.read"))):
    _garantir(sc)
    return {a["id"]: S.placar(sc.db, sc.ws, a["id"]) for a in do_workspace(sc.ws.slug) if not atuacao or a["id"] == atuacao}


class MetaIn(BaseModel):
    atuacao: str
    metrica: str = Field(pattern=r"^[a-z0-9_]{2,60}$")
    periodo: str = Field("dia", pattern="^(dia|semana|mes)$")
    alvo: float
    unidade: str = Field("", max_length=20)
    direcao: str = Field("min", pattern="^(min|max)$")
    ativo: bool = True
    nota: str | None = Field(None, max_length=2000)


@router.post("/w/{ws_slug}/executor/metas")
def upsert_meta(body: MetaIn, sc: EScope = Depends(escopo("executor.write"))):
    if body.atuacao not in {a["id"] for a in do_workspace(sc.ws.slug)}:
        raise HTTPException(422, "atuação não pertence a este workspace")
    g = sc.db.scalar(select(Goal).where(Goal.workspace_id == sc.ws.id, Goal.atuacao == body.atuacao,
                                        Goal.metrica == body.metrica, Goal.periodo == body.periodo))
    antes = None
    if g is None:
        g = Goal(workspace_id=sc.ws.id, origem=f"definida por {sc.actor}", updated_by=sc.actor, **body.model_dump(exclude={"nota"}), nota=body.nota)
        sc.db.add(g)
    else:
        antes = {"alvo": g.alvo, "direcao": g.direcao, "ativo": g.ativo}
        g.alvo, g.unidade, g.direcao, g.ativo, g.nota, g.updated_by = body.alvo, body.unidade, body.direcao, body.ativo, body.nota, sc.actor
    audit(sc.db, sc.actor, "executor.meta", workspace_id=sc.ws.id, target=f"{body.atuacao}/{body.metrica}",
          detail={"antes": antes, "depois": body.model_dump()})
    sc.db.commit()
    return {"ok": True, "id": str(g.id)}


@router.delete("/w/{ws_slug}/executor/metas/{gid}")
def del_meta(gid: str, sc: EScope = Depends(escopo("executor.write"))):
    g = sc.db.scalar(select(Goal).where(Goal.id == _uuid(gid), Goal.workspace_id == sc.ws.id))
    if g is None:
        raise HTTPException(404, "meta não encontrada")
    audit(sc.db, sc.actor, "executor.meta_removida", workspace_id=sc.ws.id, target=f"{g.atuacao}/{g.metrica}", detail={"alvo": g.alvo})
    sc.db.delete(g)
    sc.db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ planos
@router.get("/w/{ws_slug}/executor/planos")
def planos(atuacao: str | None = None, sc: EScope = Depends(escopo("executor.read", "executor.read"))):
    q = select(ActuationPlan).where(ActuationPlan.workspace_id == sc.ws.id)
    if atuacao:
        q = q.where(ActuationPlan.atuacao == atuacao)
    return {"itens": [_plano(p) for p in sc.db.scalars(q.order_by(ActuationPlan.atuacao, ActuationPlan.versao.desc()).limit(200))]}


class PlanoIn(BaseModel):
    atuacao: str
    racional: str = Field(min_length=10, max_length=8000)
    tarefas: list[dict]


@router.post("/w/{ws_slug}/executor/planos")
def propor(body: PlanoIn, sc: EScope = Depends(escopo("executor.write", "executor.propose"))):
    if body.atuacao not in {a["id"] for a in do_workspace(sc.ws.slug)}:
        raise HTTPException(422, "atuação não pertence a este workspace")
    try:
        p = S.propor(sc.db, sc.ws, body.atuacao, body.tarefas, body.racional, sc.actor, "claude" if sc.agente else "humano")
    except ValueError as e:
        raise HTTPException(422, str(e))
    sc.db.commit()
    return _plano(p)


class DecisaoIn(BaseModel):
    aprovar: bool
    motivo: str | None = Field(None, max_length=2000)


@router.post("/w/{ws_slug}/executor/planos/{pid}/decisao")
def decidir_plano(pid: str, body: DecisaoIn, sc: EScope = Depends(escopo("executor.approve"))):
    p = sc.db.scalar(select(ActuationPlan).where(ActuationPlan.id == _uuid(pid), ActuationPlan.workspace_id == sc.ws.id))
    if p is None:
        raise HTTPException(404, "plano não encontrado")
    if not body.aprovar and not body.motivo:
        raise HTTPException(422, "rejeição precisa de motivo")
    try:
        S.decidir(sc.db, sc.ws, p, body.aprovar, sc.actor, body.motivo)
    except ValueError as e:
        raise HTTPException(409, str(e))
    sc.db.commit()
    return _plano(p)


# ------------------------------------------------------------------ aprendizados
@router.get("/w/{ws_slug}/executor/aprendizados")
def listar_aprendizados(atuacao: str | None = None, status: str = "ativo", sc: EScope = Depends(escopo("executor.read", "executor.read"))):
    q = select(Learning).where(Learning.workspace_id == sc.ws.id, Learning.status == status)
    if atuacao:
        q = q.where(Learning.atuacao == atuacao)
    return {"itens": [{"id": str(l.id), "atuacao": l.atuacao, "tipo": l.tipo, "texto": l.texto, "evidencia": l.evidencia,
                       "peso": l.peso, "fonte": l.fonte, "status": l.status, "por": l.created_by, "em": l.created_at.isoformat()}
                      for l in sc.db.scalars(q.order_by(Learning.atuacao, Learning.peso.desc()).limit(1000))]}


class AprendizadoIn(BaseModel):
    atuacao: str
    tipo: str = Field(pattern="^(regra_dono|funcionou|falhou|trava|mensagem_vencedora|mensagem_proibida|mensagem_fraca|objecao|horario|observacao)$")
    texto: str = Field(min_length=3, max_length=4000)
    evidencia: dict = Field(default_factory=dict)
    peso: float = Field(1.0, ge=0, le=100)


@router.post("/w/{ws_slug}/executor/aprendizados")
def criar_aprendizado(body: AprendizadoIn, sc: EScope = Depends(escopo("executor.write", "executor.propose"))):
    if body.atuacao not in {a["id"] for a in do_workspace(sc.ws.slug)}:
        raise HTTPException(422, "atuação não pertence a este workspace")
    if len(json.dumps(body.evidencia)) > 8000:
        raise HTTPException(422, "evidência grande demais")
    novo = S.aprender(sc.db, sc.ws, body.atuacao, body.tipo, body.texto, body.evidencia,
                      "sessão Claude" if sc.agente else f"manual: {sc.actor}", sc.actor, body.peso)
    audit(sc.db, sc.actor, "executor.aprendizado", workspace_id=sc.ws.id, target=body.atuacao, detail={"tipo": body.tipo, "novo": bool(novo)})
    sc.db.commit()
    return {"ok": True, "novo": bool(novo)}


class StatusIn(BaseModel):
    status: str = Field(pattern="^(ativo|arquivado)$")


@router.patch("/w/{ws_slug}/executor/aprendizados/{lid}")
def mudar_aprendizado(lid: str, body: StatusIn, sc: EScope = Depends(escopo("executor.write"))):
    l = sc.db.scalar(select(Learning).where(Learning.id == _uuid(lid), Learning.workspace_id == sc.ws.id))
    if l is None:
        raise HTTPException(404, "aprendizado não encontrado")
    l.status = body.status
    audit(sc.db, sc.actor, "executor.aprendizado_status", workspace_id=sc.ws.id, target=str(l.id), detail=body.model_dump())
    sc.db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ execuções
@router.get("/w/{ws_slug}/executor/execucoes")
def execucoes(atuacao: str | None = None, status: str | None = None, limite: int = 100,
              sc: EScope = Depends(escopo("executor.read", "executor.read"))):
    q = select(TaskRun).where(TaskRun.workspace_id == sc.ws.id)
    if atuacao:
        q = q.where(TaskRun.atuacao == atuacao)
    if status:
        q = q.where(TaskRun.status == status)
    return {"itens": [{"id": r.id, "atuacao": r.atuacao, "tarefa": r.tarefa_id, "tipo": r.tipo, "versao": r.plano_versao,
                       "slot": r.slot, "modo": r.modo, "status": r.status, "resultado": r.resultado, "erro": r.erro,
                       "inicio": r.started_at.isoformat(), "fim": r.finished_at.isoformat() if r.finished_at else None}
                      for r in sc.db.scalars(q.order_by(TaskRun.started_at.desc()).limit(min(max(limite, 1), 500)))]}


class RodarIn(BaseModel):
    atuacao: str
    tarefa: str


@router.post("/w/{ws_slug}/executor/rodar")
def rodar_agora(body: RodarIn, sc: EScope = Depends(escopo("executor.write"))):
    """Roda uma tarefa do plano ativo fora do horário (mesmas travas de modo)."""
    a = POR_ID.get(body.atuacao)
    if a is None or a["workspace"] != sc.ws.slug:
        raise HTTPException(404, "atuação não encontrada")
    m = S.modo(sc.db, sc.ws, a["id"])
    if m == "off":
        raise HTTPException(409, "executor em off (ou kill switch ativo) para esta atuação")
    p = S.plano_ativo(sc.db, sc.ws, a["id"])
    t = next((x for x in (p.tarefas if p else []) if x["id"] == body.tarefa), None)
    if t is None:
        raise HTTPException(404, "tarefa não está no plano ativo")
    agora = datetime.now(timezone.utc)
    plat = None
    if m == "on":
        from bx.executor.binaryplat import BinaryPlat, governar
        plat = governar(_plat_factory() if _plat_factory else BinaryPlat.do_ambiente(), sc.ws)
    run = S.executar_tarefa(sc.db, sc.ws, a, p, t, f"manual-{agora:%Y%m%dT%H%M%S%f}", m, plat, agora)
    if run is None:
        raise HTTPException(409, "esta tarefa acabou de ser disparada; tente de novo")
    audit(sc.db, sc.actor, "executor.rodar", workspace_id=sc.ws.id, target=f"{a['id']}/{t['id']}", detail={"status": run.status})
    sc.db.commit()
    return {"id": run.id, "status": run.status, "resultado": run.resultado, "erro": run.erro}


class ConcluirIn(BaseModel):
    resultado: dict = Field(default_factory=dict)
    ok: bool = True


@router.post("/w/{ws_slug}/executor/execucoes/{rid}/concluir")
def concluir(rid: int, body: ConcluirIn, sc: EScope = Depends(escopo("executor.write", "executor.report"))):
    """A sessão Opus conclui a tarefa de vídeo (ou o legado a que estava esperando)."""
    r = sc.db.scalar(select(TaskRun).where(TaskRun.id == rid, TaskRun.workspace_id == sc.ws.id))
    if r is None:
        raise HTTPException(404, "execução não encontrada")
    if r.status not in ("aguardando_opus", "aguardando_legado"):
        raise HTTPException(409, f"execução está {r.status}")
    r.status, r.resultado, r.finished_at = ("executada" if body.ok else "falhou"), {**r.resultado, "conclusao": body.resultado}, datetime.now(timezone.utc)
    audit(sc.db, sc.actor, "executor.concluir", workspace_id=sc.ws.id, target=str(rid), detail={"ok": body.ok})
    sc.db.commit()
    return {"ok": True}


class LeituraIn(BaseModel):
    atuacao: str
    metrica: str = Field(pattern=r"^[a-z0-9_]{2,60}$")
    valor: float
    dia: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    fonte: str = Field("legado", pattern=r"^[a-z0-9_]{2,40}$")


@router.post("/w/{ws_slug}/executor/leituras")
def leitura(body: LeituraIn, sc: EScope = Depends(escopo("executor.write", "executor.report"))):
    """O agente legado relata o que fez (disparos, lidos, reuniões, e-mails…)."""
    a = POR_ID.get(body.atuacao)
    if a is None or a["workspace"] != sc.ws.slug or body.fonte == "scanner":
        raise HTTPException(422, "atuação inválida ou fonte reservada")
    S.registrar_leitura(sc.db, sc.ws, a["id"], body.metrica, body.dia or S._dia_local(a, datetime.now(timezone.utc)), body.valor, body.fonte)
    sc.db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ envio (liga/desliga a entrega do que foi aprovado)
def _envio(sc) -> dict:
    from bx.executor import chatwoot_vivo as vivo
    env = S.config(sc.db, sc.ws).get("envio") or {}
    falta = []
    if S.modo(sc.db, sc.ws) != "on":
        falta.append("o executor não está ligado")
    if not vivo.ligado(sc.db, sc.ws):
        falta.append("a integração Chatwoot não está ligada")
    if vivo._http() is None:
        falta.append("o token do Chatwoot não está no cofre")
    parados = sc.db.scalar(select(func.count()).select_from(ExecAction).where(
        ExecAction.workspace_id == sc.ws.id, ExecAction.status == "aprovado", ExecAction.tipo.in_(vivo.TIPOS_ENVIO))) or 0
    return {"ligado": bool(env.get("desde")), "desde": env.get("desde"), "pausado": env.get("pausado"), "falta": falta, "aprovados_na_fila": parados}


@router.get("/w/{ws_slug}/executor/envio")
def ver_envio(sc: EScope = Depends(escopo("executor.read", "executor.read"))):
    return _envio(sc)


class EnvioIn(BaseModel):
    ligar: bool
    confirmo: bool = False


@router.post("/w/{ws_slug}/executor/envio")
def mudar_envio(body: EnvioIn, sc: EScope = Depends(escopo("executor.approve"))):
    """Só uma pessoa liga. Ao ligar, vale o que for aprovado DAQUI PARA A FRENTE: aprovação antiga não dispara."""
    if sc.agente or sc.ws.is_demo:
        raise HTTPException(403, "só uma pessoa da direção liga o envio")
    if body.ligar and not body.confirmo:
        raise HTTPException(422, "confirme para ligar o envio")
    S.salvar_config(sc.db, sc.ws, envio={"desde": datetime.now(timezone.utc).isoformat(), "por": sc.actor, "falhas": 0} if body.ligar else {})
    audit(sc.db, sc.actor, "executor.envio_" + ("ligado" if body.ligar else "desligado"), workspace_id=sc.ws.id)
    sc.db.commit()
    return _envio(sc)


# ------------------------------------------------------------------ outbox
@router.get("/w/{ws_slug}/executor/outbox")
def outbox(status: str | None = "aguardando_aprovacao", atuacao: str | None = None, tipo: str | None = None, limite: int = 100,
           sc: EScope = Depends(escopo("executor.read", "executor.report"))):
    agora = datetime.now(timezone.utc)
    for x in sc.db.scalars(select(ExecAction).where(ExecAction.workspace_id == sc.ws.id, ExecAction.status.in_(("aguardando_aprovacao", "aprovado")),
                                                    ExecAction.expira_em.is_not(None), ExecAction.expira_em < agora)):
        x.status = "expirado"
    sc.db.commit()
    q = select(ExecAction).where(ExecAction.workspace_id == sc.ws.id)
    if status:
        q = q.where(ExecAction.status == status)
    if atuacao:
        q = q.where(ExecAction.atuacao == atuacao)
    if tipo:
        q = q.where(ExecAction.tipo == tipo)
    return {"itens": [_acao(x) for x in sc.db.scalars(q.order_by(ExecAction.created_at.desc()).limit(min(max(limite, 1), 500)))]}


class AcaoDecisaoIn(BaseModel):
    aprovar: bool
    motivo: str | None = Field(None, max_length=2000)
    texto: str | None = Field(None, max_length=4000)  # aprovar com edição


@router.post("/w/{ws_slug}/executor/outbox/{aid}/decisao")
def decidir_acao(aid: str, body: AcaoDecisaoIn, sc: EScope = Depends(escopo("executor.approve"))):
    x = sc.db.scalar(select(ExecAction).where(ExecAction.id == _uuid(aid), ExecAction.workspace_id == sc.ws.id))
    if x is None:
        raise HTTPException(404, "ação não encontrada")
    if x.status != "aguardando_aprovacao":
        raise HTTPException(409, f"ação está {x.status}")
    if not body.aprovar and not body.motivo:
        raise HTTPException(422, "rejeição precisa de motivo (vira aprendizado para a análise)")
    if body.texto and x.tipo in ("mensagem", "email", "nota"):
        if S.PROIBIDO.search(S._norm(body.texto)):
            raise HTTPException(422, "texto tem promessa falsa (interesse/cadastro/pedido que a pessoa não fez)")
        x.conteudo = {**x.conteudo, "texto_original": x.conteudo.get("texto"), "texto": body.texto}
    elif body.texto and x.tipo == "post":
        x.conteudo = {**x.conteudo, "legenda_original": x.conteudo.get("legenda"), "legenda": body.texto}
    x.status = "aprovado" if body.aprovar else "rejeitado"
    x.decidido_por, x.decidido_em, x.motivo = sc.actor, datetime.now(timezone.utc), body.motivo
    audit(sc.db, sc.actor, "executor.outbox_" + x.status, workspace_id=sc.ws.id, target=str(x.id),
          detail={"atuacao": x.atuacao, "tipo": x.tipo, "editado": bool(body.texto), "motivo": body.motivo})
    sc.db.commit()
    return _acao(x)


@router.post("/w/{ws_slug}/executor/outbox/pegar")
def pegar(atuacao: str, tipo: str | None = None, limite: int = 25, sc: EScope = Depends(escopo("executor.approve", "executor.report"))):
    """O agente que tem a ferramenta pega o que foi aprovado (status vira em_envio; ninguém mais pega)."""
    q = select(ExecAction).where(ExecAction.workspace_id == sc.ws.id, ExecAction.atuacao == atuacao, ExecAction.status == "aprovado")
    if tipo:
        q = q.where(ExecAction.tipo == tipo)
    q = q.order_by(ExecAction.decidido_em).limit(min(max(limite, 1), 100)).with_for_update(skip_locked=True)
    itens = list(sc.db.scalars(q))
    for x in itens:
        x.status, x.resultado = "em_envio", {**x.resultado, "pego_por": sc.actor, "pego_em": datetime.now(timezone.utc).isoformat()}
    sc.db.commit()
    return {"itens": [_acao(x) for x in itens]}


class ResultadoIn(BaseModel):
    enviado: bool
    desfecho: str | None = Field(None, max_length=60)  # ex.: respondeu, positivo, optout, reuniao, sem_resposta
    detalhe: dict = Field(default_factory=dict)


@router.post("/w/{ws_slug}/executor/outbox/{aid}/resultado")
def resultado(aid: str, body: ResultadoIn, sc: EScope = Depends(escopo("executor.approve", "executor.report"))):
    x = sc.db.scalar(select(ExecAction).where(ExecAction.id == _uuid(aid), ExecAction.workspace_id == sc.ws.id))
    if x is None:
        raise HTTPException(404, "ação não encontrada")
    if x.status not in ("em_envio", "enviado"):
        raise HTTPException(409, f"ação está {x.status}")
    x.status = "enviado" if body.enviado else "falhou"
    x.resultado = {**x.resultado, "desfecho": body.desfecho or x.resultado.get("desfecho"), "detalhe": body.detalhe,
                   "relatado_por": sc.actor, "relatado_em": datetime.now(timezone.utc).isoformat()}
    sc.db.commit()
    return _acao(x)


# ------------------------------------------------------------------ análise (sessão Claude) e dataset (Forja)
@router.get("/w/{ws_slug}/executor/analise")
def analise(dias: int = 7, sc: EScope = Depends(escopo("executor.read", "executor.read"))):
    _garantir(sc)
    out = S.analise(sc.db, sc.ws, min(max(dias, 1), 60))
    sc.db.commit()
    return out


@router.get("/w/{ws_slug}/executor/dataset.jsonl")
def dataset(atuacao: str, sc: EScope = Depends(escopo("executor.write", "executor.read"))):
    if atuacao not in {a["id"] for a in do_workspace(sc.ws.slug)}:
        raise HTTPException(404, "atuação não encontrada")
    linhas = S.dataset_treino(sc.db, sc.ws, atuacao)
    audit(sc.db, sc.actor, "executor.dataset", workspace_id=sc.ws.id, target=atuacao, detail={"linhas": len(linhas)})
    sc.db.commit()
    return Response("\n".join(json.dumps(l, ensure_ascii=False) for l in linhas), media_type="application/x-ndjson",
                    headers={"Content-Disposition": f'attachment; filename="treino-{sc.ws.slug}-{atuacao}.jsonl"'})


# ------------------------------------------------------------------ tokens de agente
@router.get("/w/{ws_slug}/executor/tokens")
def listar_tokens(sc: EScope = Depends(escopo("executor.agentes"))):
    return {"permissoes": T.PERMS, "itens": [
        {"id": str(t.id), "nome": t.nome, "perms": t.perms, "criado_por": t.created_by, "criado_em": t.created_at.isoformat(),
         "expira_em": t.expires_at.isoformat(), "revogado_em": t.revoked_at.isoformat() if t.revoked_at else None,
         "ultimo_uso": t.last_used_at.isoformat() if t.last_used_at else None}
        for t in sc.db.scalars(select(AgentToken).where(AgentToken.workspace_id == sc.ws.id).order_by(AgentToken.created_at.desc()))]}


class TokenIn(BaseModel):
    nome: str = Field(min_length=2, max_length=80)
    perms: list[str]
    dias: int = 90


@router.post("/w/{ws_slug}/executor/tokens")
def criar_token(body: TokenIn, sc: EScope = Depends(escopo("executor.agentes"))):
    try:
        row, bruto = T.criar(sc.db, sc.ws, body.nome, body.perms, sc.actor, body.dias)
    except ValueError as e:
        raise HTTPException(422, str(e))
    audit(sc.db, sc.actor, "executor.token_criado", workspace_id=sc.ws.id, target=body.nome, detail={"perms": row.perms, "dias": body.dias})
    sc.db.commit()
    return {"id": str(row.id), "token": bruto, "aviso": "Copie agora: ele não aparece de novo. Guarde no cofre, nunca em chat ou repositório."}


@router.delete("/w/{ws_slug}/executor/tokens/{tid}")
def revogar_token(tid: str, sc: EScope = Depends(escopo("executor.agentes"))):
    t = sc.db.scalar(select(AgentToken).where(AgentToken.id == _uuid(tid), AgentToken.workspace_id == sc.ws.id))
    if t is None:
        raise HTTPException(404, "token não encontrado")
    t.revoked_at = t.revoked_at or datetime.now(timezone.utc)
    audit(sc.db, sc.actor, "executor.token_revogado", workspace_id=sc.ws.id, target=t.nome)
    sc.db.commit()
    return {"ok": True}
