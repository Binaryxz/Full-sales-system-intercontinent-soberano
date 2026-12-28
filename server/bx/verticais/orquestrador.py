"""IA orquestradora por vertical.

O dono (ou a sessão Claude Opus, via instrução) escreve um pedido. A orquestradora lê a vertical inteira e devolve
resposta + ações. Cada ação é validada aqui e só muda algo quando alguém com permissão aplica (ou quando a autonomia
"aplicar" está ligada e a ação é de baixo risco). Nada de envio a contato sai daqui: mensagens vão para a outbox.
"""
from __future__ import annotations

import json
import re
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx.auth.core import audit, can
from bx.db.models import Competitor, Goal, Instruction, MessageVersion, Orchestration, Vertical, Workspace
from bx.executor import service as ex
from bx.executor.atuacoes import POR_ID
from bx.executor.binaryplat import BinaryPlatErro, mascarar
from bx.verticais import importador as imp
from bx.verticais import service as vs

# tipo -> (permissão de quem aplica, baixo risco = pode ser aplicada pela autonomia)
ACOES: dict[str, tuple[str, bool]] = {
    "aprendizado": ("executor.write", True),
    "rotina": ("executor.write", True),
    "ia_prompt": ("executor.write", True),
    "mensagem_teste": ("executor.write", True),
    "plano": ("executor.write", True),        # vira proposta; a aprovação segue a regra do executor
    "meta": ("executor.write", False),
    "radar_adicionar": ("radar.write", False),
    "radar_remover": ("radar.write", False),
    "treinar": ("ai.train", False),
    "polimata": ("ai.act", False),
}
TIPOS_APRENDIZADO = {"regra_dono", "funcionou", "falhou", "mensagem_vencedora", "mensagem_proibida", "mensagem_fraca", "objecao",
                     "horario", "observacao"}

SISTEMA = """Você é a IA orquestradora da vertical "{nome}" da plataforma comercial. Você recebe a leitura completa da vertical
(produto, ICP, metas e placar, métricas, versões de mensagem com taxa, aprendizados, rotina, planos com tetos, IAs e as instruções
do dono) e um pedido. Responda SOMENTE com JSON válido, sem texto fora dele:
{{"resposta": "explicação curta em português, com números da leitura", "acoes": [ ... ]}}
Ações possíveis (use só as necessárias; nenhuma se o pedido for só pergunta):
- {{"tipo":"meta","metrica":"...","alvo":0,"direcao":"min|max","periodo":"dia|semana|mes","unidade":"","motivo":"..."}}
- {{"tipo":"aprendizado","tipo_aprendizado":"regra_dono|funcionou|falhou|mensagem_vencedora|mensagem_proibida|objecao|horario|observacao","texto":"..."}}
- {{"tipo":"rotina","texto":"rotina inteira reescrita em markdown","motivo":"..."}}
- {{"tipo":"ia_prompt","papel":"orquestradora|sdr|conteudo|analista|<novo>","prompt":"prompt inteiro","modelo":"opcional","motivo":"..."}}
- {{"tipo":"mensagem_teste","etapa":"abertura|followup|primeira_resposta","texto":"nova versão para testar","motivo":"..."}}
- {{"tipo":"plano","atuacao":"<id de atuação da vertical>","tarefas":[lista completa no formato dos planos],"racional":"..."}}
- {{"tipo":"radar_adicionar","nome":"empresa","site":"https://...","notas":"..."}} / {{"tipo":"radar_remover","nome":"empresa"}}
- {{"tipo":"treinar","papel":"sdr|...","motivo":"..."}}  (treino na Forja do Polímata com as versões vencedoras)
- {{"tipo":"polimata","ferramenta":"listar_ias|ver_pipeline|forja_status|criar_ia|rodar|conversar","argumentos":{{}},"motivo":"..."}}
Regras: quantidades dentro dos tetos; nunca texto que afirme que a pessoa pediu, se cadastrou ou demonstrou interesse;
vídeo só pelo Opus; sem telefone, e-mail ou nome de contato; não invente números."""


def _json(texto: str) -> dict:
    t = texto.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    i, j = t.find("{"), t.rfind("}")
    if i == -1 or j <= i:
        return {"resposta": texto, "acoes": []}
    try:
        d = json.loads(t[i:j + 1])
        return d if isinstance(d, dict) else {"resposta": texto, "acoes": []}
    except json.JSONDecodeError:
        return {"resposta": texto, "acoes": []}


def validar(db: Db, ws: Workspace, v: Vertical, a: dict) -> dict:
    """Normaliza e marca `erro` quando a ação não pode ser aplicada. Nunca levanta."""
    a = {k: val for k, val in (a or {}).items() if k not in ("valido", "erro", "aplicada", "resultado")}
    t = a.get("tipo")
    erro = None
    try:
        if t not in ACOES:
            erro = f"tipo desconhecido: {t}"
        elif t == "meta":
            a["alvo"] = float(a["alvo"])
            if a.get("direcao", "min") not in ("min", "max") or a.get("periodo", "dia") not in ("dia", "semana", "mes"):
                erro = "direcao/periodo inválidos"
            elif not re.fullmatch(r"[a-z0-9_]{2,60}", str(a.get("metrica", ""))):
                erro = "métrica inválida"
        elif t == "aprendizado":
            if a.get("tipo_aprendizado") not in TIPOS_APRENDIZADO or len(str(a.get("texto", ""))) < 3:
                erro = "aprendizado sem tipo válido ou texto"
        elif t in ("rotina", "ia_prompt") and len(str(a.get("texto" if t == "rotina" else "prompt", ""))) < 20:
            erro = "texto curto demais"
        elif t == "ia_prompt" and not re.fullmatch(r"[a-z0-9_]{2,40}", str(a.get("papel", ""))):
            erro = "papel inválido"
        elif t == "mensagem_teste":
            if ex.PROIBIDO.search(imp.norm(str(a.get("texto", "")))):
                erro = "texto proibido (afirma que a pessoa pediu/se interessou)"
            elif a.get("etapa") not in ("abertura", "followup", "primeira_resposta") or len(str(a.get("texto", ""))) < 5:
                erro = "etapa ou texto inválido"
        elif t == "plano":
            if a.get("atuacao") not in (v.atuacoes or []):
                erro = "atuação não pertence a esta vertical"
            else:
                errs = ex.validar(a["atuacao"], a.get("tarefas") or [])
                erro = "; ".join(errs) if errs else None
        elif t in ("radar_adicionar", "radar_remover") and len(str(a.get("nome", ""))) < 2:
            erro = "nome da empresa ausente"
        elif t == "treinar" and not ws_pode_treinar(db, ws):
            erro = "dados da Core não treinam modelos sem autorização registrada"
        elif t == "polimata" and not str(a.get("ferramenta", "")):
            erro = "ferramenta ausente"
    except (KeyError, TypeError, ValueError) as e:
        erro = f"ação incompleta ({type(e).__name__})"
    a["valido"], a["erro"] = erro is None, erro
    return a


def ws_pode_treinar(db: Db, ws: Workspace) -> bool:
    if ws.slug != "core":
        return True
    from bx.db.models import IntegrationSetting
    row = db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id, IntegrationSetting.integration == "polimata"))
    return bool(row and (row.config or {}).get("core_training_authorized"))


def orquestrar(db: Db, ws: Workspace, v: Vertical, prompt: str, alvo: str, por: str, plat, polimata: Callable | None = None,
               origem: str = "humano", instrucao_id=None, pipeline_id: str | None = None) -> Orchestration:
    ctx = vs.contexto(db, ws, v)
    o = Orchestration(workspace_id=ws.id, vertical=v.code, alvo=alvo, prompt=prompt[:20000], por=por, origem=origem,
                      instrucao_id=instrucao_id, acoes=[])
    if alvo == "abliterated":
        if plat is None:
            raise RuntimeError("Binary plat sem chave (BX_BINARY_PLAT_KEY): a orquestradora não roda")
        ia = vs.ia_ativa(db, ws, v.code, "orquestradora")
        from bx import atendimento as reunioes
        sistema = SISTEMA.format(nome=v.nome) + reunioes.regra(db, ws) + ("\n\nInstruções próprias desta orquestradora:\n" + ia.prompt if ia else "")
        try:
            bruto = plat.chat(sistema, "LEITURA DA VERTICAL:\n" + json.dumps(ctx, ensure_ascii=False, default=str)[:60000] +
                              "\n\nPEDIDO:\n" + prompt, max_tokens=3000, model=ia.modelo if ia else None)
        except BinaryPlatErro as e:
            raise RuntimeError(f"Binary plat falhou: {e}") from e
        d = _json(bruto)
        o.resposta = str(d.get("resposta") or "")[:20000]
        o.acoes = [validar(db, ws, v, a) for a in (d.get("acoes") or [])[:20] if isinstance(a, dict)]
    elif alvo == "polimata":
        if polimata is None:
            raise RuntimeError("Polímata indisponível")
        resumo = json.dumps({k: ctx[k] for k in ("vertical", "metas", "metricas")}, ensure_ascii=False, default=str)[:12000]
        r = polimata("conversar", {"pipeline_id": pipeline_id or "", "texto": mascarar(f"{prompt}\n\nContexto da vertical:\n{resumo}"),
                                   "intencao": "question"}, f"orquestração da vertical {v.code}")
        o.resposta = str(r.get("result") or json.dumps(r, ensure_ascii=False))[:20000]
    else:
        raise ValueError("alvo deve ser abliterated ou polimata")
    db.add(o)
    db.flush()
    audit(db, por, "vertical.orquestracao", workspace_id=ws.id, target=v.code,
          detail={"alvo": alvo, "origem": origem, "acoes": [a.get("tipo") for a in o.acoes]})
    return o


def aplicar(db: Db, ws: Workspace, v: Vertical, o: Orchestration, indices: list[int] | None, por: str, role: str | None,
            plat=None, polimata: Callable | None = None, autor_tipo: str = "humano", so_baixo_risco: bool = False) -> list[dict]:
    """Aplica as ações escolhidas. Cada uma checa permissão e volta a validar (o estado pode ter mudado)."""
    acoes = [dict(a) for a in o.acoes]
    out = []
    for i, a in enumerate(acoes):
        if indices is not None and i not in indices:
            continue
        if a.get("aplicada"):
            out.append({"indice": i, "ok": False, "erro": "já aplicada"})
            continue
        a = validar(db, ws, v, a)
        perm, baixo = ACOES.get(a.get("tipo"), ("", False))
        if not a["valido"]:
            res = {"ok": False, "erro": a["erro"]}
        elif so_baixo_risco and not baixo:
            res = {"ok": False, "erro": "fica para o dono aplicar (não é baixo risco)"}
        elif role is not None and not can(role, perm):
            res = {"ok": False, "erro": f"papel sem permissão {perm}"}
        else:
            try:
                res = {"ok": True, "resultado": _aplicar_uma(db, ws, v, a, por, plat, polimata, autor_tipo)}
            except Exception as e:  # falha fechado: registra e segue
                res = {"ok": False, "erro": str(e)[:300]}
        if res["ok"]:
            a["aplicada"], a["resultado"] = True, res["resultado"]
        acoes[i] = {**a, **({"erro": res.get("erro")} if not res["ok"] else {})}
        out.append({"indice": i, **res})
    o.acoes = acoes
    feitas = sum(1 for a in acoes if a.get("aplicada"))
    o.status = "aplicada" if acoes and feitas == len(acoes) else "parcial" if feitas else o.status
    audit(db, por, "vertical.orquestracao_aplicada", workspace_id=ws.id, target=v.code, detail={"resultados": out})
    db.flush()
    return out


def _aplicar_uma(db: Db, ws: Workspace, v: Vertical, a: dict, por: str, plat, polimata, autor_tipo: str):
    t = a["tipo"]
    if t == "meta":
        g = db.scalar(select(Goal).where(Goal.workspace_id == ws.id, Goal.atuacao == vs.K(v.code), Goal.metrica == a["metrica"],
                                         Goal.periodo == a.get("periodo", "dia")))
        if g is None:
            g = Goal(workspace_id=ws.id, atuacao=vs.K(v.code), metrica=a["metrica"], periodo=a.get("periodo", "dia"), alvo=a["alvo"],
                     updated_by=por)
            db.add(g)
        g.alvo, g.direcao, g.unidade, g.updated_by = a["alvo"], a.get("direcao", "min"), str(a.get("unidade", ""))[:20], por
        g.origem = f"orquestradora: {str(a.get('motivo', ''))[:250]}"
        return {"meta": a["metrica"], "alvo": a["alvo"]}
    if t == "aprendizado":
        n = ex.aprender(db, ws, vs.K(v.code), a["tipo_aprendizado"], str(a["texto"]), {"origem": "orquestradora"}, "orquestradora", por)
        return {"criado": bool(n)}
    if t == "rotina":
        r = vs.nova_rotina(db, ws, v.code, str(a["texto"]), por, a.get("motivo"))
        return {"rotina_versao": r.versao}
    if t == "ia_prompt":
        r = vs.nova_ia(db, ws, v.code, a["papel"], por, a.get("motivo"), prompt=str(a["prompt"]), modelo=a.get("modelo"))
        return {"papel": r.papel, "versao": r.versao}
    if t == "mensagem_teste":
        k = imp.chave_versao(str(a["texto"]))
        m = db.scalar(select(MessageVersion).where(MessageVersion.workspace_id == ws.id, MessageVersion.vertical == v.code,
                                                   MessageVersion.etapa == a["etapa"], MessageVersion.chave == k))
        if m is None:
            n = len(db.scalars(select(MessageVersion.id).where(MessageVersion.workspace_id == ws.id, MessageVersion.vertical == v.code,
                                                               MessageVersion.etapa == a["etapa"])).all())
            m = MessageVersion(workspace_id=ws.id, vertical=v.code, etapa=a["etapa"], chave=k, versao=n + 1,
                               texto=mascarar(str(a["texto"]))[:4000], origem="ia", status="teste")
            db.add(m)
            db.flush()
        return {"versao": m.versao, "status": m.status}
    if t == "plano":
        p = ex.propor(db, ws, a["atuacao"], a["tarefas"], str(a.get("racional") or "orquestradora"), por,
                      "claude" if autor_tipo == "claude" else "humano")
        return {"plano": f"{p.atuacao} v{p.versao}", "status": p.status}
    if t == "radar_adicionar":
        if db.scalar(select(Competitor).where(Competitor.workspace_id == ws.id, Competitor.name == a["nome"])):
            c = db.scalar(select(Competitor).where(Competitor.workspace_id == ws.id, Competitor.name == a["nome"]))
            c.status = "tracked"
            if v.radar_produto and v.radar_produto not in (c.products or []):
                c.products = [*(c.products or []), v.radar_produto]
            return {"reativado": c.name}
        site = str(a.get("site") or "") or None
        if site and not site.startswith(("http://", "https://")):
            site = None
        db.add(Competitor(workspace_id=ws.id, name=str(a["nome"])[:120], website=site, category="other",
                          products=[v.radar_produto] if v.radar_produto else [], markets=[], status="tracked",
                          notes=str(a.get("notas") or "")[:4000] or None))
        return {"adicionado": a["nome"]}
    if t == "radar_remover":
        c = db.scalar(select(Competitor).where(Competitor.workspace_id == ws.id, Competitor.name == a["nome"]))
        if c is None:
            raise ValueError("empresa não está no radar")
        if c.category == "self":
            raise ValueError("a referência Binary XZ não sai do radar")
        c.status = "archived"
        for s in c.sources:
            s.active = False
        return {"arquivado": c.name}
    if t == "treinar":
        return treinar(db, ws, v, a.get("papel", "sdr"), por, polimata, a.get("motivo"))
    if t == "polimata":
        if polimata is None:
            raise RuntimeError("Polímata indisponível")
        return polimata(str(a["ferramenta"]), dict(a.get("argumentos") or {}), str(a.get("motivo") or "orquestradora"))
    raise ValueError(t)


def treinar(db: Db, ws: Workspace, v: Vertical, papel: str, por: str, polimata, motivo: str | None) -> dict:
    """Treino na Forja: tema com o produto, o ICP e as versões vencedoras (sem contato). O resultado fica na versão da IA."""
    if not ws_pode_treinar(db, ws):
        raise PermissionError("dados da Core não treinam modelos sem autorização registrada")
    if polimata is None:
        raise RuntimeError("Polímata indisponível")
    ia = vs.ia_ativa(db, ws, v.code, papel)
    if ia is None:
        raise ValueError(f"IA {papel} não existe nesta vertical")
    vencedoras = sorted([x for e in vs.versoes(db, ws, v.code).values() for x in e if x["enviadas"] >= vs.MIN_AMOSTRA],
                        key=lambda x: -((x["taxa_conversao"] or 0) * 3 + (x["taxa_resposta"] or 0)))[:10]
    tema = (f"{v.nome} · {papel}. Produto: {v.produto.get('proposta', '')}. ICP: {'; '.join(v.icp.get('segmentos', []))}. "
            f"Mensagens que mais convertem: " + " | ".join(f"«{x['texto'][:240]}» (resposta {x['taxa_resposta']}, conversão {x['taxa_conversao']})"
                                                           for x in vencedoras))
    nome = f"bx-{ws.slug}-{v.code}-{papel}-v{ia.versao}"
    r = polimata("treinar_na_forja", {"tema": mascarar(tema)[:6000], "nome": nome, "n": 200}, motivo or f"treino {nome}")
    ia.remoto = {**(ia.remoto or {}), "treino": {"nome": nome, "por": por, "resultado": str(r.get("result") or r)[:2000],
                                                 "simulado": bool(r.get("simulated"))}}
    return {"treino": nome, "simulado": bool(r.get("simulated"))}


def processar_instrucao(db: Db, ws: Workspace, i: Instruction, plat, polimata=None, por: str = "orquestradora") -> Orchestration | None:
    """Transforma o que o dono pediu em ações. Com autonomia 'aplicar', as de baixo risco já entram; o resto espera o dono."""
    alvos = [vs.get(db, ws, i.vertical)] if i.vertical else [x for x in vs.lista(db, ws) if x.ativo]
    ultima = None
    for v in [x for x in alvos if x]:
        o = orquestrar(db, ws, v, f"Instrução do dono (registrada na sessão {i.origem}): {i.texto}\n"
                                  "Transforme em mudanças concretas nesta vertical, se couber. Se não couber aqui, sem ações.",
                       "abliterated", por, plat, polimata, origem="instrucao", instrucao_id=i.id)
        if ex.config(db, ws)["autonomia_claude"] == "aplicar":
            aplicar(db, ws, v, o, None, "autonomia:aplicar", None, plat, polimata, autor_tipo="claude", so_baixo_risco=True)
        ultima = o
    i.status = "processada"
    i.orquestracao_id = ultima.id if ultima else None
    return ultima


def pendentes(db: Db, ws: Workspace) -> list[Instruction]:
    return list(db.scalars(select(Instruction).where(Instruction.workspace_id == ws.id, Instruction.status == "pendente")
                           .order_by(Instruction.created_at).limit(5)))


def ativa_por_id(atuacao: str) -> bool:
    return atuacao in POR_ID
