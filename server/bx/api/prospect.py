"""Prospecção Brasil (base pública de CNPJ): ICP, importação, fila de leads, enriquecimento, aprovação para o CRM."""
from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from bx.api.deps import Scope, scoped
from bx.auth.core import audit
from bx.db.models import ProspectBatch, ProspectLead
from bx.prospect import cnpj as C
from bx.prospect import perfis as P
from bx.prospect import service as S

Vert = Literal["fintech", "agro", "retail"]
from bx.settings import get_settings

router = APIRouter(prefix="/api")
MAX_CSV = 50 * 1024 * 1024
_search_factory = None  # testes substituem
_juiz_factory = None


def search_factory():
    if _search_factory:
        return _search_factory()
    from bx import cofre
    key = get_settings().brave_key
    k = key.get_secret_value() if key else cofre.get("brave_key")
    if not k:
        return None
    from bx.prospect.enrich import brave
    return brave(k)


def _lead(sc: Scope, lid: str) -> ProspectLead:
    try:
        k = uuid.UUID(lid)
    except ValueError:
        raise HTTPException(404, "lead não encontrado")
    l = sc.db.scalar(select(ProspectLead).where(ProspectLead.id == k, ProspectLead.workspace_id == sc.ws.id))
    if l is None:
        raise HTTPException(404, "lead não encontrado")
    return l


def _out(l: ProspectLead, full: bool = False) -> dict:
    d = {"id": str(l.id), "vertical": l.vertical, "cnpj": l.cnpj, "razao_social": l.razao_social, "nome_fantasia": l.nome_fantasia,
         "uf": l.uf, "municipio": l.municipio, "capital_social": l.capital_social, "match_cnae": l.match_cnae,
         "motivo_match": l.motivo_match, "palavra_chave": l.palavra_chave, "score": l.score, "stage": l.stage,
         "decisor": l.decisor_nome, "decisor_qualificacao": l.decisor_qualificacao, "telefone": l.phone_e164,
         "email": l.email, "suprimido": l.suppressed, "enriquecido": l.enriched_at is not None,
         "site": (l.enrichment or {}).get("site_oficial"), "confianca": (l.enrichment or {}).get("confianca"),
         "ja_chamado": (l.historico or {}).get("chamado"), "ja_chamado_certeza": (l.historico or {}).get("certeza"),
         "ja_chamado_onde": ", ".join(sorted({c["onde"] for c in (l.historico or {}).get("canais") or [] if c.get("chamado")}))[:160] or None,
         "ja_chamado_em": (l.historico or {}).get("ultimo")}
    if full:
        tab = P.perfil(l.vertical)["cnaes"]
        d |= {"score_reasons": l.score_reasons, "cnaes_alvo": [{"codigo": c, "peso": tab.get(c, (0, ""))[0],
                                                                "descricao": tab.get(c, (0, ""))[1]} for c in l.cnaes_alvo],
              "cnae_principal": l.cnae_principal, "inicio_atividade": l.inicio_atividade, "telefones": l.phones,
              "enrichment": l.enrichment, "historico": l.historico, "historico_em": l.historico_em.isoformat() if l.historico_em else None,
              "discard_reason": l.discard_reason, "decided_by": l.decided_by,
              "decided_at": l.decided_at.isoformat() if l.decided_at else None,
              "account_id": str(l.account_id) if l.account_id else None, "batch_id": l.batch_id}
    return d


@router.get("/w/{ws_slug}/prospect")
def overview(sc: Scope = Depends(scoped("prospect.read"))):
    lotes = sc.db.scalars(select(ProspectBatch).where(ProspectBatch.workspace_id == sc.ws.id)
                          .order_by(ProspectBatch.id.desc()).limit(10))
    return {"modo": S.mode(sc.db, sc.ws), "icp": S.icp(sc.db, sc.ws), "busca_configurada": search_factory() is not None,
            "cnaes": [{"codigo": c, "peso": p, "descricao": d} for c, (p, d) in C.CNAES_ALVO.items()],
            "peso_total": C.PESO_TOTAL, "palavras_chave": C.PALAVRAS_CHAVE, "resumo": S.resumo(sc.db, sc.ws),
            "verticais": {v: {"nome": p["nome"], "icp": S.icp(sc.db, sc.ws, v), "fonte": p["fonte"],
                              "abordagem": p["nota_abordagem"], "palavras_chave": p["palavras"], "excluir": p["excluir"],
                              "cnaes": [{"codigo": c, "peso": w, "descricao": d} for c, (w, d) in p["cnaes"].items()]}
                          for v, p in P.PERFIS.items()},
            "por_vertical": S.por_vertical(sc.db, sc.ws),
            "lotes": [{"id": b.id, "vertical": (b.params or {}).get("vertical", "fintech"), "fonte": b.source, "referencia": b.reference, "stats": b.stats, "por": b.created_by,
                       "em": b.created_at.isoformat()} for b in lotes]}


class IcpIn(BaseModel):
    vertical: Vert = "fintech"
    limiar: float = Field(ge=0.05, le=1)
    capital_maximo: float | None = Field(default=None, ge=0)
    capital_minimo: float | None = Field(default=None, ge=0)
    max_funcionarios: int | None = Field(default=None, ge=1, le=100000)
    ufs: list[str] = Field(default_factory=list, max_length=27)
    buscar_decisor: bool = True
    lote_enriquecimento: int = Field(default=25, ge=1, le=200)


@router.put("/w/{ws_slug}/prospect/icp")
def salvar_icp(body: IcpIn, sc: Scope = Depends(scoped("prospect.write"))):
    row = S.setting(sc.db, sc.ws)
    novo = body.model_dump(exclude={"vertical"}) | {"ufs": [u.upper()[:2] for u in body.ufs]}
    if body.vertical == "fintech":
        antes = (row.config or {}).get("icp")
        row.config = {**(row.config or {}), "icp": novo}
    else:
        pv = dict((row.config or {}).get("icp_vertical") or {})
        antes = pv.get(body.vertical)
        pv[body.vertical] = novo
        row.config = {**(row.config or {}), "icp_vertical": pv}
    audit(sc.db, sc.user.email, "prospect.icp", workspace_id=sc.ws.id, target=body.vertical, detail={"antes": antes, "depois": novo})
    return S.icp(sc.db, sc.ws, body.vertical)


@router.post("/w/{ws_slug}/prospect/importar")
async def importar(arquivo: UploadFile = File(...), referencia: str | None = Form(default=None),
                   vertical: Vert = Form(default="fintech"), sc: Scope = Depends(scoped("prospect.write"))):
    """CSV no formato leads_com_socios.csv (saída de filtro_cnae.sql + join ou de filtrar_cnpjs_local.py).
    A regra do ICP é reaplicada aqui (limiar, palavra-chave, teto de capital) para não confiar no arquivo."""
    bruto = await arquivo.read(MAX_CSV + 1)
    if len(bruto) > MAX_CSV:
        raise HTTPException(413, "arquivo grande demais (máx. 50 MB; para a base nacional use `bx prospect receita`)")
    try:
        texto = bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = bruto.decode("latin-1")
    regs = S.csv_para_registros(texto, vertical)
    if not regs:
        raise HTTPException(422, "nenhuma linha com CNPJ de 14 dígitos")
    cfg = S.icp(sc.db, sc.ws, vertical)
    ok = [r for r in regs if S.no_icp(r, cfg)]
    lote = S.importar(sc.db, sc.ws, ok, "csv", (referencia or arquivo.filename or "")[:300], sc.user.email,
                      {"linhas": len(regs), "fora_do_icp": len(regs) - len(ok), **cfg}, vertical=vertical)
    sc.db.flush()
    from bx.prospect import contatos, receita
    h = contatos.marcar(sc.db, sc.ws, list(sc.db.scalars(select(ProspectLead).where(ProspectLead.batch_id == lote.id))),
                        apollo_path=receita.apollo_path())
    lote.stats = {**lote.stats, "linhas_arquivo": len(regs), "fora_do_icp": len(regs) - len(ok), "ja_chamados": h["ja_chamados"]}
    audit(sc.db, sc.user.email, "prospect.importar", workspace_id=sc.ws.id, target=str(lote.id), detail=lote.stats)
    return {"lote": lote.id, "stats": lote.stats}


@router.get("/w/{ws_slug}/prospect/leads")
def leads(stage: str | None = None, uf: str | None = None, vertical: str | None = None, q: str | None = None, min_score: float | None = None,
          ordem: Literal["score", "recentes"] = "score", limite: int = 50, pagina: int = 1, chamado: bool | None = None,
          sc: Scope = Depends(scoped("prospect.read"))):
    qy = select(ProspectLead).where(ProspectLead.workspace_id == sc.ws.id)
    if stage:
        qy = qy.where(ProspectLead.stage == stage)
    if uf:
        qy = qy.where(ProspectLead.uf == uf.upper())
    if vertical:
        qy = qy.where(ProspectLead.vertical == vertical)
    if min_score is not None:
        qy = qy.where(ProspectLead.score >= min_score)
    if chamado is not None:
        flag = ProspectLead.historico["chamado"].as_boolean()
        qy = qy.where(flag.is_(True) if chamado else or_(flag.is_(None), flag.is_(False)))
    if q:
        like = f"%{q.strip()}%"
        qy = qy.where(or_(ProspectLead.razao_social.ilike(like), ProspectLead.nome_fantasia.ilike(like),
                          ProspectLead.cnpj.like(f"%{''.join(c for c in q if c.isdigit()) or '#'}%")))
    from sqlalchemy import func
    total = sc.db.scalar(select(func.count()).select_from(qy.subquery()))
    qy = qy.order_by(ProspectLead.score.desc() if ordem == "score" else ProspectLead.updated_at.desc())
    limite = max(1, min(limite, 200))
    rows = sc.db.scalars(qy.offset((max(pagina, 1) - 1) * limite).limit(limite))
    return {"total": total, "itens": [_out(l) for l in rows]}


@router.get("/w/{ws_slug}/prospect/leads/{lid}")
def lead(lid: str, sc: Scope = Depends(scoped("prospect.read"))):
    return _out(_lead(sc, lid), full=True)


class EnriquecerIn(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=200)
    limite: int | None = Field(default=None, ge=1, le=200)
    vertical: Vert | None = None


@router.post("/w/{ws_slug}/prospect/enriquecer")
def enriquecer(body: EnriquecerIn, sc: Scope = Depends(scoped("prospect.write"))):
    ids = []
    for i in body.ids:
        try:
            ids.append(uuid.UUID(i))
        except ValueError:
            raise HTTPException(422, "id inválido")
    juiz = _juiz_factory() if _juiz_factory else None
    r = S.enriquecer(sc.db, sc.ws, search_factory, juiz=juiz, limite=body.limite, ids=ids or None, vertical=body.vertical)
    audit(sc.db, sc.user.email, "prospect.enriquecer", workspace_id=sc.ws.id, detail=r)
    return r


class DecisaoIn(BaseModel):
    acao: Literal["aprovar", "descartar", "reabrir"]
    motivo: str | None = Field(default=None, max_length=200)


@router.post("/w/{ws_slug}/prospect/leads/{lid}/decisao")
def decidir(lid: str, body: DecisaoIn, sc: Scope = Depends(scoped("prospect.write"))):
    l = _lead(sc, lid)
    from datetime import datetime, timezone
    if body.acao == "aprovar":
        try:
            acc = S.aprovar(sc.db, sc.ws, l, sc.user.email)
        except ValueError as e:
            raise HTTPException(409, str(e))
        detail = {"account_id": str(acc.id)}
    elif body.acao == "descartar":
        if not body.motivo:
            raise HTTPException(422, "informe o motivo do descarte")
        l.stage, l.discard_reason = "descartado", body.motivo
        l.decided_by, l.decided_at = sc.user.email, datetime.now(timezone.utc)
        detail = {"motivo": body.motivo}
    else:
        if l.stage == "aprovado":
            raise HTTPException(409, "lead já virou conta no CRM")
        l.stage = "enriquecido" if l.enriched_at else ("validado" if (l.phone_e164 or l.email) else "filtrado")
        l.discard_reason = None
        detail = {}
    audit(sc.db, sc.user.email, f"prospect.{body.acao}", workspace_id=sc.ws.id, target=l.cnpj, detail=detail)
    return _out(l, full=True)


@router.delete("/w/{ws_slug}/prospect/leads/{lid}")
def esquecer(lid: str, sc: Scope = Depends(scoped("prospect.write"))):
    """Eliminação (LGPD): apaga o lead. Conta já criada no CRM segue o fluxo de exclusão do CRM."""
    l = _lead(sc, lid)
    cnpj = l.cnpj
    sc.db.delete(l)
    audit(sc.db, sc.user.email, "prospect.esquecer", workspace_id=sc.ws.id, target=cnpj)
    return {"ok": True}


@router.get("/w/{ws_slug}/prospect/exportar.csv")
def exportar(stage: str = "aprovado", sc: Scope = Depends(scoped("prospect.write"))):
    rows = list(sc.db.scalars(select(ProspectLead).where(ProspectLead.workspace_id == sc.ws.id, ProspectLead.stage == stage,
                                                         ProspectLead.suppressed.is_(False)).order_by(ProspectLead.score.desc())))
    audit(sc.db, sc.user.email, "prospect.exportar", workspace_id=sc.ws.id, detail={"stage": stage, "linhas": len(rows)})
    return Response(S.exportar_csv(rows), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="leads_{stage}.csv"'})


# ----------------------------------------------------------------------------- e-mail (fila de aprovação)

class EmailIn(BaseModel):
    assunto: str = Field(min_length=3, max_length=200)
    texto: str = Field(min_length=10, max_length=4000)


@router.post("/w/{ws_slug}/prospect/leads/{lid}/email")
def email_lead(lid: str, body: EmailIn, sc: Scope = Depends(scoped("prospect.write"))):
    """Põe um e-mail na fila do executor, esperando o dono aprovar. Nada sai daqui."""
    from datetime import datetime, timedelta, timezone
    from bx.db.models import ExecAction
    from bx.executor import service as EX
    l = _lead(sc, lid)
    if not l.email:
        raise HTTPException(422, "lead sem e-mail")
    if l.suppressed:
        raise HTTPException(409, "contato em lista de supressão")
    if EX.PROIBIDO.search(EX._norm(body.texto)):
        raise HTTPException(422, "texto tem promessa falsa (interesse/cadastro/pedido que a pessoa não fez)")
    atu = {"agro": "prospeccao_agro", "retail": "prospeccao_retail"}.get(l.vertical, "prospeccao_br")
    x = ExecAction(workspace_id=sc.ws.id, atuacao=atu, tipo="email", risco="R2", destino_ref=f"lead:{l.id}",
                   status="aguardando_aprovacao", expira_em=datetime.now(timezone.utc) + timedelta(days=3),
                   conteudo={"assunto": body.assunto, "texto": body.texto, "empresa": l.nome_fantasia or l.razao_social,
                             "vertical": l.vertical}, resultado={})
    sc.db.add(x)
    sc.db.flush()
    audit(sc.db, sc.user.email, "prospect.email_rascunho", workspace_id=sc.ws.id, target=str(x.id))
    sc.db.commit()
    return {"id": str(x.id), "status": x.status}


@router.post("/w/{ws_slug}/email/verificar")
def email_verificar(sc: Scope = Depends(scoped("prospect.write"))):
    from bx import email_zoho
    return email_zoho.verificar()


@router.post("/w/{ws_slug}/email/teste")
def email_teste(sc: Scope = Depends(scoped("prospect.write"))):
    """Envia um e-mail de teste só para quem clicou (o próprio dono). Não toca em contato nenhum."""
    from bx import email_zoho
    try:
        para = email_zoho.enviar_teste()["para"]
    except Exception as e:   # noqa: BLE001
        audit(sc.db, sc.user.email, "email.teste_falhou", workspace_id=sc.ws.id)
        sc.db.commit()
        return {"ok": False, "erro": str(e)[:300]}
    audit(sc.db, sc.user.email, "email.teste", workspace_id=sc.ws.id)
    sc.db.commit()
    return {"ok": True, "para": para}


# ------------------------------------------------------------------ Apollo (lista de vocês na rotina)

@router.post("/w/{ws_slug}/apollo/verificar")
def apollo_verificar(sc: Scope = Depends(scoped("prospect.write"))):
    from bx.prospect import apollo
    return apollo.verificar()


@router.post("/w/{ws_slug}/apollo/sincronizar")
def apollo_sincronizar(sc: Scope = Depends(scoped("fronts.write"))):
    from bx.prospect import apollo, contatos, receita
    try:
        r = apollo.sincronizar(receita.apollo_path())
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    leads = list(sc.db.scalars(select(ProspectLead).where(ProspectLead.workspace_id == sc.ws.id,
                                                          ProspectLead.stage.in_(("filtrado", "validado", "enriquecido")))))
    h = contatos.marcar(sc.db, sc.ws, leads, apollo_path=receita.apollo_path())
    audit(sc.db, sc.user.email, "prospect.apollo_sync", workspace_id=sc.ws.id, detail=r)
    sc.db.commit()
    return r | h
