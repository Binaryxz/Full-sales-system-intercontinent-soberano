"""Verticais: produto, ICP, métricas, metas, aprendizados por versão, mensagens e logs, chats, radar, conteúdo, rotina,
IAs e orquestração. Pessoas entram por cookie; a sessão Claude (Opus) entra com token de agente para ler o contexto,
registrar instruções e pedir orquestração."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from bx.api import ai as ai_api
from bx.api.executor import EScope, escopo
from bx.auth.core import audit, can
from bx.db.models import (AuditEvent, Competitor, ExecAction, Goal, ImportBatch, Instruction, Learning, MessageVersion,
                          Orchestration, ScanSnapshot, TaskRun, VConversation, Vertical)
from bx.executor import service as ex
from bx.executor.atuacoes import POR_ID, do_workspace
from bx.executor.binaryplat import BinaryPlat, BinaryPlatErro, governar
from bx.scanner import store
from bx.settings import get_settings
from bx.verticais import importador as imp
from bx.verticais import orquestrador as orq
from bx.verticais import service as vs

router = APIRouter(prefix="/api")
_plat_factory = None  # testes substituem
_chatwoot_http = None  # testes substituem
MAX_IMPORT = 300 * 1024 * 1024
CORES = ("mint", "lime", "agro", "sky", "coral", "purple")


def _plat(ws=None):
    p = _plat_factory() if _plat_factory else BinaryPlat.do_ambiente()
    return governar(p, ws) if ws is not None else p


def _garantir(sc: EScope) -> None:
    if not sc.db.scalar(select(Vertical.id).where(Vertical.workspace_id == sc.ws.id).limit(1)):
        vs.semear(sc.db, sc.ws, "seed")
        sc.db.commit()


def _v(sc: EScope, code: str) -> Vertical:
    _garantir(sc)
    v = vs.get(sc.db, sc.ws, code)
    if v is None:
        raise HTTPException(404, "vertical não encontrada")
    return v


def _polimata(sc: EScope):
    if sc.agente:
        return None
    return lambda tool, args, reason: ai_api.executar(sc.db, sc.ws, sc.role, sc.actor, tool, args, reason)


def _vert(v: Vertical) -> dict:
    return {"code": v.code, "nome": v.nome, "cor": v.cor, "ordem": v.ordem, "ativo": v.ativo, "produto": v.produto, "icp": v.icp,
            "atuacoes": v.atuacoes, "chatwoot": v.chatwoot, "radar_produto": v.radar_produto, "marcas": v.marcas,
            "paises": v.paises or [], "atualizado_por": v.updated_by, "atualizado_em": v.updated_at.isoformat() if v.updated_at else None}


def _orq(o: Orchestration) -> dict:
    return {"id": str(o.id), "alvo": o.alvo, "prompt": o.prompt, "resposta": o.resposta, "acoes": o.acoes, "status": o.status,
            "origem": o.origem, "por": o.por, "criado_em": o.created_at.isoformat()}


def _instr(i: Instruction) -> dict:
    return {"id": str(i.id), "vertical": i.vertical, "origem": i.origem, "texto": i.texto, "status": i.status, "por": i.por,
            "orquestracao_id": str(i.orquestracao_id) if i.orquestracao_id else None, "criado_em": i.created_at.isoformat()}


# ------------------------------------------------------------------ lista e cadastro
@router.get("/w/{ws_slug}/verticais")
def listar(sc: EScope = Depends(escopo("executor.read", "executor.read"))) -> dict:
    _garantir(sc)
    out = []
    for v in vs.lista(sc.db, sc.ws):
        m = vs.metricas(sc.db, sc.ws, v, 90)
        pl = ex.placar(sc.db, sc.ws, vs.K(v.code))
        out.append({**{k: val for k, val in _vert(v).items() if k in ("code", "nome", "cor", "ativo", "atuacoes")},
                    "proposta": v.produto.get("proposta"), "totais_30d": m["totais"]["30d"], "totais_90d": m["totais"]["90d"], "historico": m["historico"],
                    "metas_ok": sum(1 for x in pl if x["status"] == "ok"), "metas_fora": sum(1 for x in pl if x["status"] == "fora"),
                    "metas_sem_dado": sum(1 for x in pl if x["status"] == "sem_dado"),
                    "serie": [{"dia": x["dia"], "conversas": x.get("conversas_iniciadas", 0) + x.get("conversas_recebidas", 0),
                               "conversoes": x.get("conversoes", 0)} for x in m["serie"]]})
    return {"verticais": out, "atuacoes_disponiveis": [{"id": a["id"], "nome": a["nome"]} for a in do_workspace(sc.ws.slug)],
            "binary_plat": bool(get_settings().binary_plat_key or __import__("bx.cofre").cofre.get("binary_plat_key")) or _plat_factory is not None,
            "polimata": bool(get_settings().polimata_url or __import__("bx.cofre").cofre.get("polimata_url")) or ai_api._client_factory is not None}


class NovaVertical(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9_]{2,40}$")
    nome: str = Field(min_length=2, max_length=120)
    cor: str = "mint"


@router.post("/w/{ws_slug}/verticais", status_code=201)
def criar(body: NovaVertical, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    _garantir(sc)
    if vs.get(sc.db, sc.ws, body.code):
        raise HTTPException(409, "já existe uma vertical com esse código")
    v = Vertical(workspace_id=sc.ws.id, code=body.code, nome=body.nome, cor=body.cor if body.cor in CORES else "mint",
                 ordem=len(vs.lista(sc.db, sc.ws)) + 1, produto={}, icp={}, atuacoes=[], chatwoot={"caixas": [], "etiquetas": []},
                 marcas=[], updated_by=sc.actor)
    sc.db.add(v)
    sc.db.flush()
    for papel, (nome, prompt) in vs.PAPEIS.items():
        vs.nova_ia(sc.db, sc.ws, v.code, papel, sc.actor, "versão inicial", prompt=prompt.format(nome=v.nome, produto="", icp=""), nome=nome)
    vs.nova_rotina(sc.db, sc.ws, v.code, f"# Rotina · {v.nome}\n\nEscreva aqui a rotina desta vertical.", sc.actor, "criação")
    audit(sc.db, sc.actor, "vertical.criada", workspace_id=sc.ws.id, target=v.code)
    sc.db.commit()
    return _vert(v)


@router.get("/w/{ws_slug}/verticais/{code}")
def detalhe(code: str, sc: EScope = Depends(escopo("executor.read", "executor.read"))) -> dict:
    v = _v(sc, code)
    db, ws = sc.db, sc.ws
    rot = vs.rotina_atual(db, ws, code)
    from bx.db.models import VerticalRoutine
    hist_rot = db.execute(select(VerticalRoutine.versao, VerticalRoutine.autor, VerticalRoutine.motivo, VerticalRoutine.created_at)
                          .where(VerticalRoutine.workspace_id == ws.id, VerticalRoutine.vertical == code)
                          .order_by(VerticalRoutine.versao.desc()).limit(30)).all()
    ias = {p: [{"id": str(x.id), "versao": x.versao, "nome": x.nome, "motor": x.motor, "modelo": x.modelo, "prompt": x.prompt,
                "status": x.status, "autor": x.autor, "motivo": x.motivo, "remoto": x.remoto, "criado_em": x.created_at.isoformat()}
               for x in lst[:15]] for p, lst in vs.ias(db, ws, code).items()}
    planos = {}
    for aid in v.atuacoes or []:
        p = ex.plano_ativo(db, ws, aid)
        if p and aid in POR_ID:
            planos[aid] = {"id": str(p.id), "nome": POR_ID[aid]["nome"], "versao": p.versao, "tarefas": p.tarefas,
                           "tetos": POR_ID[aid]["tetos"], "fuso": POR_ID[aid]["fuso"], "modo": ex.modo(db, ws, aid),
                           "propostas": db.scalar(select(func.count()).select_from(ex.ActuationPlan).where(
                               ex.ActuationPlan.workspace_id == ws.id, ex.ActuationPlan.atuacao == aid,
                               ex.ActuationPlan.status == "proposto"))}
    imports = db.scalars(select(ImportBatch).where(ImportBatch.workspace_id == ws.id, ImportBatch.vertical == code)
                         .order_by(ImportBatch.created_at.desc()).limit(20))
    orqs = db.scalars(select(Orchestration).where(Orchestration.workspace_id == ws.id, Orchestration.vertical == code)
                      .order_by(Orchestration.created_at.desc()).limit(20))
    instr = db.scalars(select(Instruction).where(Instruction.workspace_id == ws.id,
                                                 or_(Instruction.vertical == code, Instruction.vertical.is_(None)))
                       .order_by(Instruction.created_at.desc()).limit(50))
    return {"vertical": _vert(v), "paises": vs.paises(db, ws, v), "metricas": vs.metricas(db, ws, v, 90), "metas": ex.placar(db, ws, vs.K(code)),
            "rotina": {"versao": rot.versao, "texto": rot.texto, "autor": rot.autor, "motivo": rot.motivo,
                       "criado_em": rot.created_at.isoformat()} if rot else None,
            "rotina_historico": [{"versao": a, "autor": b, "motivo": c, "em": d.isoformat()} for a, b, c, d in hist_rot],
            "planos": planos, "ias": ias, "importacoes": [{"id": str(b.id), "arquivo": b.arquivo, "tipo": b.tipo, "resumo": b.resumo,
                                                            "por": b.por, "em": b.created_at.isoformat()} for b in imports],
            "orquestracoes": [_orq(o) for o in orqs], "instrucoes": [_instr(i) for i in instr],
            "autonomia_claude": ex.config(db, ws)["autonomia_claude"], "tipos_tarefa": ex.TIPOS,
            "atuacoes_disponiveis": [{"id": a["id"], "nome": a["nome"]} for a in do_workspace(ws.slug)]}


class VerticalPatch(BaseModel):
    nome: str | None = Field(default=None, min_length=2, max_length=120)
    cor: str | None = None
    ativo: bool | None = None
    produto: dict | None = None
    icp: dict | None = None
    atuacoes: list[str] | None = None
    chatwoot: dict | None = None
    radar_produto: str | None = None
    marcas: list[str] | None = None
    paises: list[dict] | None = None


@router.patch("/w/{ws_slug}/verticais/{code}")
def editar(code: str, body: VerticalPatch, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    v = _v(sc, code)
    d = body.model_dump(exclude_unset=True)
    if "atuacoes" in d:
        validas = {a["id"] for a in do_workspace(sc.ws.slug)}
        fora = [a for a in d["atuacoes"] if a not in validas]
        if fora:
            raise HTTPException(422, f"atuações de outro workspace ou inexistentes: {fora}")
    if "cor" in d and d["cor"] not in CORES:
        raise HTTPException(422, f"cor deve ser uma de {CORES}")
    if "chatwoot" in d:
        cx = d["chatwoot"].get("caixas") or []
        if not all(isinstance(c, dict) and isinstance(c.get("conta"), int) and isinstance(c.get("caixa"), int) for c in cx):
            raise HTTPException(422, "caixas: lista de {conta, caixa} numéricos")
        contas_ws = store.account_map(get_settings().chatwoot_accounts)
        if any(contas_ws.get(c["conta"], sc.ws.slug) != sc.ws.slug for c in cx):
            raise HTTPException(422, "caixa de conta do Chatwoot de outro workspace")
    if "paises" in d:
        validas = {a["id"] for a in do_workspace(sc.ws.slug)}
        limpos = []
        for p in d["paises"]:
            cod = str(p.get("codigo") or "").upper()
            if not (len(cod) == 2 and cod.isalpha()) or not str(p.get("nome") or "").strip():
                raise HTTPException(422, "país precisa de código de 2 letras e nome")
            if any(a not in validas for a in p.get("atuacoes") or []):
                raise HTTPException(422, f"{cod}: atuação de outro workspace ou inexistente")
            cx = p.get("caixas") or []
            if not all(isinstance(c, dict) and isinstance(c.get("conta"), int) and isinstance(c.get("caixa"), int) for c in cx):
                raise HTTPException(422, f"{cod}: caixas como lista de {{conta, caixa}} numéricos")
            limpos.append({"codigo": cod, "nome": str(p["nome"])[:60], "idioma": str(p.get("idioma") or "")[:10],
                           "fuso": str(p.get("fuso") or "")[:40], "moeda": str(p.get("moeda") or "")[:3].upper(),
                           "atuacoes": list(p.get("atuacoes") or []), "caixas": cx, "sufixo": str(p.get("sufixo") or "")[:20],
                           "status": p.get("status") if p.get("status") in ("ativo", "planejado", "pausado") else "ativo"})
        if len({p["codigo"] for p in limpos}) != len(limpos):
            raise HTTPException(422, "país repetido")
        d["paises"] = limpos
    for k, val in d.items():
        setattr(v, k, val)
    v.updated_by = sc.actor
    audit(sc.db, sc.actor, "vertical.editada", workspace_id=sc.ws.id, target=code, detail={"campos": sorted(d)})
    sc.db.commit()
    return _vert(v)


# ------------------------------------------------------------------ métricas, versões e aprendizados
@router.get("/w/{ws_slug}/verticais/{code}/versoes")
def versoes(code: str, desde: str | None = None, sc: EScope = Depends(escopo("executor.read", "executor.read"))) -> dict:
    _v(sc, code)
    return {"etapas": vs.versoes(sc.db, sc.ws, code, desde), "min_amostra": vs.MIN_AMOSTRA}


class VersaoPatch(BaseModel):
    status: str = Field(pattern="^(ativa|teste|arquivada)$")


@router.patch("/w/{ws_slug}/verticais/{code}/versoes/{vid}")
def versao_status(code: str, vid: uuid.UUID, body: VersaoPatch, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    _v(sc, code)
    m = sc.db.scalar(select(MessageVersion).where(MessageVersion.id == vid, MessageVersion.workspace_id == sc.ws.id,
                                                  MessageVersion.vertical == code))
    if m is None:
        raise HTTPException(404, "versão não encontrada")
    m.status = body.status
    audit(sc.db, sc.actor, "vertical.versao", workspace_id=sc.ws.id, target=code, detail={"versao": m.versao, "etapa": m.etapa, "status": m.status})
    sc.db.commit()
    return {"id": str(m.id), "status": m.status}


@router.get("/w/{ws_slug}/verticais/{code}/aprendizados")
def aprendizados(code: str, status: str = "ativo", sc: EScope = Depends(escopo("executor.read", "executor.read"))) -> dict:
    v = _v(sc, code)
    chaves = [vs.K(code), *(v.atuacoes or [])]
    rows = sc.db.scalars(select(Learning).where(Learning.workspace_id == sc.ws.id, Learning.atuacao.in_(chaves), Learning.status == status)
                         .order_by(Learning.peso.desc(), Learning.created_at.desc()).limit(400))
    return {"itens": [{"id": str(l.id), "atuacao": l.atuacao, "tipo": l.tipo, "texto": l.texto, "evidencia": l.evidencia, "peso": l.peso,
                       "fonte": l.fonte, "status": l.status, "criado_em": l.created_at.isoformat()} for l in rows]}


class AprendizadoIn(BaseModel):
    tipo: str = Field(pattern="^[a-z_]{3,30}$")
    texto: str = Field(min_length=3, max_length=4000)


@router.post("/w/{ws_slug}/verticais/{code}/aprendizados", status_code=201)
def aprendizado_novo(code: str, body: AprendizadoIn, sc: EScope = Depends(escopo("executor.write", "executor.propose"))) -> dict:
    _v(sc, code)
    n = ex.aprender(sc.db, sc.ws, vs.K(code), body.tipo, body.texto, {"origem": "agente" if sc.agente else "dono"},
                    "sessão Claude" if sc.agente else "dono", sc.actor, peso=2.0)
    sc.db.commit()
    return {"criado": bool(n)}


class MetaIn(BaseModel):
    metrica: str = Field(pattern=r"^[a-z0-9_]{2,60}$")
    alvo: float
    direcao: str = Field(default="min", pattern="^(min|max)$")
    periodo: str = Field(default="dia", pattern="^(dia|semana|mes)$")
    unidade: str = Field(default="", max_length=20)
    ativo: bool = True
    nota: str | None = Field(default=None, max_length=1000)


@router.post("/w/{ws_slug}/verticais/{code}/metas")
def meta(code: str, body: MetaIn, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    _v(sc, code)
    g = sc.db.scalar(select(Goal).where(Goal.workspace_id == sc.ws.id, Goal.atuacao == vs.K(code), Goal.metrica == body.metrica,
                                        Goal.periodo == body.periodo))
    if g is None:
        g = Goal(workspace_id=sc.ws.id, atuacao=vs.K(code), metrica=body.metrica, periodo=body.periodo, alvo=body.alvo,
                 origem="dono", updated_by=sc.actor)
        sc.db.add(g)
    g.alvo, g.direcao, g.unidade, g.ativo, g.nota, g.updated_by = body.alvo, body.direcao, body.unidade, body.ativo, body.nota, sc.actor
    audit(sc.db, sc.actor, "vertical.meta", workspace_id=sc.ws.id, target=code, detail=body.model_dump())
    sc.db.commit()
    return {"metas": ex.placar(sc.db, sc.ws, vs.K(code))}


@router.delete("/w/{ws_slug}/verticais/{code}/metas/{gid}")
def meta_remover(code: str, gid: uuid.UUID, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    _v(sc, code)
    g = sc.db.scalar(select(Goal).where(Goal.id == gid, Goal.workspace_id == sc.ws.id, Goal.atuacao == vs.K(code)))
    if g is None:
        raise HTTPException(404, "meta não encontrada")
    sc.db.delete(g)
    audit(sc.db, sc.actor, "vertical.meta_removida", workspace_id=sc.ws.id, target=code, detail={"metrica": g.metrica})
    sc.db.commit()
    return {"metas": ex.placar(sc.db, sc.ws, vs.K(code))}


# ------------------------------------------------------------------ importação do histórico
@router.post("/w/{ws_slug}/verticais/{code}/importar")
async def importar(code: str, arquivos: list[UploadFile] = File(...), meus_nomes: str = Form(""), formato_data: str = Form("dmy"),
                   sc: EScope = Depends(escopo("executor.write"))) -> dict:
    v = _v(sc, code)
    meus = {n.strip() for n in meus_nomes.split(",") if n.strip()}
    lote = imp.Lote()
    total = 0
    nomes = []
    for f in arquivos[:200]:
        b = await f.read(MAX_IMPORT + 1)
        total += len(b)
        if total > MAX_IMPORT:
            raise HTTPException(413, "arquivos grandes demais (máx. 300 MB por envio)")
        imp.ler(f.filename or "arquivo", b, meus, "mdy" if formato_data == "mdy" else "dmy", lote)
        nomes.append(f.filename or "arquivo")
    if not lote.conversas and not lote.totais and not lote.placar:
        raise HTTPException(422, {"mensagem": "nada reconhecido nos arquivos", "avisos": lote.avisos[:20]})
    r = vs.importar(sc.db, sc.ws, v, lote, ", ".join(nomes)[:300], sc.actor)
    sc.db.commit()
    return r


@router.post("/w/{ws_slug}/verticais/pacote")
def pacote(body: dict, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    """Aplica o pacote de conhecimento (handoffs) enviado pelo dono. O conteúdo é interno e não vive no repositório."""
    from bx.verticais import handoffs
    _garantir(sc)
    try:
        r = handoffs.aplicar(sc.db, sc.ws, body, sc.actor)
    except (handoffs.PacoteInvalido, KeyError, TypeError, ValueError) as e:
        sc.db.rollback()
        raise HTTPException(422, f"pacote inválido: {e}")
    sc.db.commit()
    return r


@router.post("/w/{ws_slug}/verticais/{code}/recalcular")
def recalcular(code: str, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    _v(sc, code)
    r = vs.recalcular(sc.db, sc.ws, code, sc.actor)
    sc.db.commit()
    return r


# ------------------------------------------------------------------ chats (importados + Chatwoot)
def _caixas(v: Vertical) -> set[tuple[int, int]]:
    return {(c["conta"], c["caixa"]) for c in (v.chatwoot or {}).get("caixas") or []}


def _snap(sc: EScope) -> ScanSnapshot | None:
    return sc.db.scalar(select(ScanSnapshot).where(ScanSnapshot.workspace_id == sc.ws.id)
                        .order_by(ScanSnapshot.generated_at.desc(), ScanSnapshot.id.desc()).limit(1))


@router.get("/w/{ws_slug}/verticais/{code}/conversas")
def conversas(code: str, fonte: str = "todas", resultado: str | None = None, q: str | None = None, pagina: int = 1, limite: int = 50,
              sc: EScope = Depends(escopo("executor.read"))) -> dict:
    v = _v(sc, code)
    itens: list[dict] = []
    if fonte in ("todas", "importadas"):
        qq = select(VConversation).where(VConversation.workspace_id == sc.ws.id, VConversation.vertical == code)
        if resultado in ("respondeu", "positivo", "converteu", "optout"):
            qq = qq.where(getattr(VConversation, resultado).is_(True))
        if resultado == "sem_resposta":
            qq = qq.where(VConversation.respondeu.is_(False))
        if q:
            qq = qq.where(VConversation.contato.ilike(f"%{q}%"))
        for c in sc.db.scalars(qq.order_by(VConversation.ultima.desc()).limit(1000)):
            ult = (c.mensagens or [{}])[-1]
            itens.append({"fonte": "importada", "id": str(c.id), "contato": c.contato, "canal": c.canal, "inicio": c.inicio.isoformat() if c.inicio else None,
                          "ultima": c.ultima.isoformat() if c.ultima else None, "iniciada_por": c.iniciada_por, "respondeu": c.respondeu,
                          "positivo": c.positivo, "converteu": c.converteu, "optout": c.optout, "mensagens": len(c.mensagens or []),
                          "previa": (ult.get("texto") or "")[:140], "ultima_de": ult.get("de")})
    if fonte in ("todas", "chatwoot"):
        s = _snap(sc)
        cx = _caixas(v)
        for c in (s.conversations if s and cx else []):
            if (c.get("account_id"), c.get("inbox_id")) not in cx:
                continue
            if q and q.lower() not in (c.get("contato") or "").lower():
                continue
            if resultado == "sem_resposta" and not c.get("sem_resposta_nossa"):
                continue
            hist = c.get("historico") or []
            itens.append({"fonte": "chatwoot", "id": f"{c['account_id']}/{c['id']}", "contato": c.get("contato"), "canal": "chatwoot",
                          "inicio": None, "ultima": datetime.fromtimestamp(c["ultima_atividade"], timezone.utc).isoformat() if c.get("ultima_atividade") else None,
                          "iniciada_por": c.get("iniciada_por"), "respondeu": not c.get("sem_resposta_nossa"), "positivo": False,
                          "converteu": False, "optout": bool((c.get("classes") or {}).get("optout")), "mensagens": len(hist),
                          "previa": (hist[-1].get("texto") if hist else "")[:140], "ultima_de": hist[-1].get("de") if hist else None,
                          "etiquetas": c.get("labels") or []})
    itens.sort(key=lambda x: x.get("ultima") or "", reverse=True)
    limite = max(1, min(limite, 200))
    ini = (max(pagina, 1) - 1) * limite
    return {"total": len(itens), "itens": itens[ini:ini + limite], "chatwoot_caixas": len(_caixas(v)),
            "chatwoot_ao_vivo": bool(__import__("bx.cofre").cofre.chatwoot_token())}


@router.get("/w/{ws_slug}/verticais/{code}/conversas/importada/{cid}")
def conversa_importada(code: str, cid: int, sc: EScope = Depends(escopo("executor.read"))) -> dict:
    _v(sc, code)
    c = sc.db.scalar(select(VConversation).where(VConversation.id == cid, VConversation.workspace_id == sc.ws.id, VConversation.vertical == code))
    if c is None:
        raise HTTPException(404, "conversa não encontrada")
    ab = sc.db.get(MessageVersion, c.abertura_id) if c.abertura_id else None
    return {"fonte": "importada", "contato": c.contato, "canal": c.canal, "respondeu": c.respondeu, "positivo": c.positivo,
            "converteu": c.converteu, "optout": c.optout, "mensagens": c.mensagens,
            "abertura": {"versao": ab.versao, "texto": ab.texto} if ab else None}


@router.get("/w/{ws_slug}/verticais/{code}/conversas/chatwoot/{conta}/{conv}")
def conversa_chatwoot(code: str, conta: int, conv: int, sc: EScope = Depends(escopo("executor.read"))) -> dict:
    """Histórico da conversa: ao vivo no Chatwoot quando há token; senão, o da última varredura."""
    v = _v(sc, code)
    s = _snap(sc)
    c = next((x for x in (s.conversations if s else []) if x.get("account_id") == conta and x.get("id") == conv), None)
    if c is None or (conta, c.get("inbox_id")) not in _caixas(v):
        raise HTTPException(404, "conversa não pertence a esta vertical")
    base = get_settings().chatwoot_url.rstrip("/")
    out = {"fonte": "chatwoot", "contato": c.get("contato"), "etiquetas": c.get("labels") or [], "ao_vivo": False,
           "deep_link": f"{base}/app/accounts/{conta}/conversations/{conv}",
           "mensagens": [{"t": m.get("t") or m.get("em"), "de": m.get("de"), "texto": m.get("texto")} for m in c.get("historico") or []]}
    tok = __import__("bx.cofre").cofre.chatwoot_token()
    if tok:
        try:
            http = _chatwoot_http or httpx.Client(timeout=15)
            r = http.get(f"{base}/api/v1/accounts/{conta}/conversations/{conv}/messages", headers={"api_access_token": tok})
            if r.status_code == 200:
                msgs = []
                for m in r.json().get("payload", []):
                    if m.get("message_type") in (0, 1) and m.get("content") and not m.get("private"):
                        msgs.append({"t": datetime.fromtimestamp(m["created_at"], timezone.utc).isoformat() if m.get("created_at") else None,
                                     "de": "contato" if m["message_type"] == 0 else "nos", "texto": imp.mascarar(m["content"])[:4000]})
                out.update(mensagens=msgs, ao_vivo=True)
        except (httpx.HTTPError, ValueError, KeyError):
            pass  # sem ao vivo: fica a varredura
    return out


# ------------------------------------------------------------------ mensagens e logs
@router.get("/w/{ws_slug}/verticais/{code}/logs")
def logs(code: str, limite: int = 150, sc: EScope = Depends(escopo("executor.read"))) -> dict:
    v = _v(sc, code)
    limite = max(1, min(limite, 500))
    ev = sc.db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == sc.ws.id,
                                                or_(AuditEvent.target == code, AuditEvent.target.like(f"{code}/%"),
                                                    *[AuditEvent.target.like(f"{a}%") for a in (v.atuacoes or [])]))
                       .order_by(AuditEvent.id.desc()).limit(limite))
    runs = sc.db.scalars(select(TaskRun).where(TaskRun.workspace_id == sc.ws.id, TaskRun.atuacao.in_(v.atuacoes or ["-"]))
                         .order_by(TaskRun.id.desc()).limit(limite))
    out = sc.db.scalars(select(ExecAction).where(ExecAction.workspace_id == sc.ws.id, ExecAction.atuacao.in_(v.atuacoes or ["-"]))
                        .order_by(ExecAction.created_at.desc()).limit(limite))
    return {"eventos": [{"em": e.at.isoformat() if e.at else None,
                         "por": e.actor, "acao": e.action, "alvo": e.target, "detalhe": e.detail} for e in ev],
            "execucoes": [{"em": r.started_at.isoformat() if r.started_at else None, "atuacao": r.atuacao, "tarefa": r.tarefa_id,
                           "status": r.status, "modo": r.modo, "resultado": r.resultado, "erro": r.erro} for r in runs],
            "mensagens": [{"em": x.created_at.isoformat(), "atuacao": x.atuacao, "tipo": x.tipo, "status": x.status, "destino": x.destino_ref,
                           "texto": (x.conteudo or {}).get("texto") or (x.conteudo or {}).get("legenda"), "motivo": x.motivo} for x in out]}


# ------------------------------------------------------------------ radar do segmento
@router.get("/w/{ws_slug}/verticais/{code}/radar")
def radar(code: str, sc: EScope = Depends(escopo("executor.read"))) -> dict:
    v = _v(sc, code)
    if not v.radar_produto:
        return {"produto": None, "itens": []}
    rows = sc.db.scalars(select(Competitor).where(Competitor.workspace_id == sc.ws.id, Competitor.status != "archived")
                         .order_by(Competitor.priority.desc(), Competitor.name))
    return {"produto": v.radar_produto,
            "itens": [{"id": str(c.id), "nome": c.name, "site": c.website, "categoria": c.category, "mercados": c.markets, "status": c.status,
                       "prioridade": c.priority, "preco": c.price_note, "notas": c.notes, "fontes": len(c.sources)}
                      for c in rows if v.radar_produto in (c.products or [])]}


# ------------------------------------------------------------------ rotina
class RotinaIn(BaseModel):
    texto: str = Field(min_length=10, max_length=60000)
    motivo: str | None = Field(default=None, max_length=1000)


@router.put("/w/{ws_slug}/verticais/{code}/rotina")
def rotina(code: str, body: RotinaIn, sc: EScope = Depends(escopo("executor.write", "executor.propose"))) -> dict:
    _v(sc, code)
    r = vs.nova_rotina(sc.db, sc.ws, code, body.texto, sc.actor, body.motivo)
    sc.db.commit()
    return {"versao": r.versao}


@router.get("/w/{ws_slug}/verticais/{code}/rotina/{versao}")
def rotina_versao(code: str, versao: int, sc: EScope = Depends(escopo("executor.read", "executor.read"))) -> dict:
    from bx.db.models import VerticalRoutine
    _v(sc, code)
    r = sc.db.scalar(select(VerticalRoutine).where(VerticalRoutine.workspace_id == sc.ws.id, VerticalRoutine.vertical == code,
                                                   VerticalRoutine.versao == versao))
    if r is None:
        raise HTTPException(404, "versão não encontrada")
    return {"versao": r.versao, "texto": r.texto, "autor": r.autor, "motivo": r.motivo, "em": r.created_at.isoformat()}


# ------------------------------------------------------------------ IAs
class IAIn(BaseModel):
    prompt: str = Field(min_length=20, max_length=50000)
    modelo: str | None = Field(default=None, max_length=80)
    motor: str | None = Field(default=None, pattern="^(abliterated|polimata)$")
    nome: str | None = Field(default=None, max_length=120)
    motivo: str | None = Field(default=None, max_length=1000)


@router.post("/w/{ws_slug}/verticais/{code}/ias/{papel}")
def ia_versao(code: str, papel: str, body: IAIn, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    _v(sc, code)
    if not papel.replace("_", "").isalnum() or len(papel) > 40:
        raise HTTPException(422, "papel inválido")
    try:
        r = vs.nova_ia(sc.db, sc.ws, code, papel.lower(), sc.actor, body.motivo, prompt=body.prompt, modelo=body.modelo,
                       motor=body.motor, nome=body.nome)
    except ValueError as e:
        raise HTTPException(422, str(e))
    sc.db.commit()
    return {"papel": r.papel, "versao": r.versao}


@router.post("/w/{ws_slug}/verticais/{code}/ias/{papel}/restaurar/{versao}")
def ia_restaurar(code: str, papel: str, versao: int, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    _v(sc, code)
    from bx.db.models import AIAgentVersion
    old = sc.db.scalar(select(AIAgentVersion).where(AIAgentVersion.workspace_id == sc.ws.id, AIAgentVersion.vertical == code,
                                                    AIAgentVersion.papel == papel, AIAgentVersion.versao == versao))
    if old is None:
        raise HTTPException(404, "versão não encontrada")
    r = vs.nova_ia(sc.db, sc.ws, code, papel, sc.actor, f"restaurada da v{versao}", prompt=old.prompt, modelo=old.modelo, motor=old.motor)
    sc.db.commit()
    return {"papel": r.papel, "versao": r.versao}


@router.post("/w/{ws_slug}/verticais/{code}/ias/{papel}/publicar")
def ia_publicar(code: str, papel: str, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    """Publica o prompt ativo na Binary plat (cria ou atualiza o prompt remoto da IA)."""
    _v(sc, code)
    ia = vs.ia_ativa(sc.db, sc.ws, code, papel)
    if ia is None:
        raise HTTPException(404, "IA não encontrada")
    plat = _plat(sc.ws)
    if plat is None:
        raise HTTPException(503, "Binary plat sem chave (BX_BINARY_PLAT_KEY)")
    rag = ex.config(sc.db, sc.ws).get("rag", {})
    colecoes = [rag[a] for a in (vs.get(sc.db, sc.ws, code).atuacoes or []) if a in rag][:20]
    try:
        pid = plat.salvar_prompt(f"bx-{sc.ws.slug}-{code}-{papel}", ia.prompt, f"{ia.nome} · v{ia.versao}", colecoes, (ia.remoto or {}).get("prompt_id"))
    except BinaryPlatErro as e:
        raise HTTPException(502, str(e))
    ia.remoto = {**(ia.remoto or {}), "prompt_id": pid, "publicado_v": ia.versao, "publicado_em": datetime.now(timezone.utc).isoformat()}
    audit(sc.db, sc.actor, "vertical.ia_publicada", workspace_id=sc.ws.id, target=f"{code}/{papel}", detail={"versao": ia.versao})
    sc.db.commit()
    return {"prompt_id": pid, "versao": ia.versao}


@router.post("/w/{ws_slug}/verticais/{code}/ias/{papel}/treinar")
def ia_treinar(code: str, papel: str, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    v = _v(sc, code)
    if not can(sc.role, "ai.train"):
        raise HTTPException(403, "papel sem permissão ai.train")
    try:
        r = orq.treinar(sc.db, sc.ws, v, papel, sc.actor, _polimata(sc), None)
    except PermissionError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(404, str(e))
    sc.db.commit()
    return r


# ------------------------------------------------------------------ orquestração e instruções
class OrqIn(BaseModel):
    prompt: str = Field(min_length=3, max_length=20000)
    alvo: str = Field(default="abliterated", pattern="^(abliterated|polimata)$")
    pipeline_id: str | None = Field(default=None, max_length=120)


@router.post("/w/{ws_slug}/verticais/{code}/orquestrar", status_code=201)
def orquestrar(code: str, body: OrqIn, sc: EScope = Depends(escopo("executor.write", "executor.propose"))) -> dict:
    v = _v(sc, code)
    if body.alvo == "polimata" and sc.agente:
        raise HTTPException(403, "token de agente não fala direto com o Polímata")
    try:
        o = orq.orquestrar(sc.db, sc.ws, v, body.prompt, body.alvo, sc.actor, _plat(sc.ws) if body.alvo == "abliterated" else None,
                           _polimata(sc), origem="opus" if sc.agente else "humano", pipeline_id=body.pipeline_id)
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    sc.db.commit()
    return _orq(o)


class AplicarIn(BaseModel):
    indices: list[int] | None = None


@router.post("/w/{ws_slug}/verticais/{code}/orquestracoes/{oid}/aplicar")
def aplicar(code: str, oid: uuid.UUID, body: AplicarIn, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    v = _v(sc, code)
    o = sc.db.scalar(select(Orchestration).where(Orchestration.id == oid, Orchestration.workspace_id == sc.ws.id, Orchestration.vertical == code))
    if o is None:
        raise HTTPException(404, "orquestração não encontrada")
    r = orq.aplicar(sc.db, sc.ws, v, o, body.indices, sc.actor, sc.role, _plat(sc.ws), _polimata(sc))
    sc.db.commit()
    return {"resultados": r, "orquestracao": _orq(o)}


@router.get("/w/{ws_slug}/verticais/{code}/contexto")
def contexto(code: str, sc: EScope = Depends(escopo("executor.read", "executor.read"))) -> dict:
    """Leitura completa da vertical (o que a orquestradora vê). Sem contato, telefone ou e-mail."""
    return vs.contexto(sc.db, sc.ws, _v(sc, code))


class InstrIn(BaseModel):
    texto: str = Field(min_length=3, max_length=8000)
    vertical: str | None = Field(default=None, max_length=40)


@router.get("/w/{ws_slug}/instrucoes")
def instrucoes(sc: EScope = Depends(escopo("executor.read", "executor.read"))) -> dict:
    rows = sc.db.scalars(select(Instruction).where(Instruction.workspace_id == sc.ws.id).order_by(Instruction.created_at.desc()).limit(200))
    return {"itens": [_instr(i) for i in rows]}


@router.post("/w/{ws_slug}/instrucoes", status_code=201)
def instrucao(body: InstrIn, sc: EScope = Depends(escopo("executor.write", "executor.propose"))) -> dict:
    """O que o dono pediu. A sessão Claude (Opus) registra aqui cada pedido; a orquestradora processa no heartbeat."""
    _garantir(sc)
    if body.vertical and vs.get(sc.db, sc.ws, body.vertical) is None:
        raise HTTPException(404, "vertical não encontrada")
    i = Instruction(workspace_id=sc.ws.id, vertical=body.vertical, origem="opus" if sc.agente else "dono", texto=imp.mascarar(body.texto),
                    status="pendente", por=sc.actor)
    sc.db.add(i)
    sc.db.flush()
    audit(sc.db, sc.actor, "vertical.instrucao", workspace_id=sc.ws.id, target=body.vertical or "*", detail={"origem": i.origem})
    sc.db.commit()
    return _instr(i)


@router.post("/w/{ws_slug}/instrucoes/{iid}/processar")
def processar(iid: uuid.UUID, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    i = sc.db.scalar(select(Instruction).where(Instruction.id == iid, Instruction.workspace_id == sc.ws.id))
    if i is None:
        raise HTTPException(404, "instrução não encontrada")
    plat = _plat(sc.ws)
    if plat is None:
        raise HTTPException(503, "Binary plat sem chave (BX_BINARY_PLAT_KEY)")
    try:
        o = orq.processar_instrucao(sc.db, sc.ws, i, plat, _polimata(sc), sc.actor)
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    sc.db.commit()
    return {"instrucao": _instr(i), "orquestracao": _orq(o) if o else None}


class InstrPatch(BaseModel):
    status: str = Field(pattern="^(pendente|descartada|registrada|falhou)$")


@router.patch("/w/{ws_slug}/instrucoes/{iid}")
def instrucao_status(iid: uuid.UUID, body: InstrPatch, sc: EScope = Depends(escopo("executor.write"))) -> dict:
    i = sc.db.scalar(select(Instruction).where(Instruction.id == iid, Instruction.workspace_id == sc.ws.id))
    if i is None:
        raise HTTPException(404, "instrução não encontrada")
    i.status = body.status
    sc.db.commit()
    return _instr(i)
