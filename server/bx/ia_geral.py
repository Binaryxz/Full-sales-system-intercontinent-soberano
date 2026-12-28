"""IA Geral: o dono comanda o sistema conversando com o Claude Opus 5.5.

Loop manual de ferramentas (cada chamada passa por checagem e auditoria aqui, não no modelo). Regras que falham fechado:
- a IA só move integrações para off, dry_run ou shadow: ligar envio real (on, canary, allowlist) é sempre humano;
- pausar (kill switch) é sempre permitido; soltar a pausa é humano;
- orquestração gera propostas; aplicar é humano (ou a autonomia configurada no executor);
- nada de contato, telefone ou e-mail volta nas ferramentas (o contexto das verticais já vem mascarado).
A chave da Anthropic fica no cofre do servidor (anthropic_key).
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx import cofre
from bx.auth.core import audit
from bx.db.models import (Goal, Instruction, IntegrationSetting, KillSwitchRow, TaskRun, Vertical, Workspace)

MODELO = "claude-opus-5-5"
MAX_VOLTAS = 12
MODOS_IA = ("off", "dry_run", "shadow")
_client_factory: Callable | None = None   # testes substituem

SISTEMA = """Você é a IA Geral do bxsales, a plataforma comercial da Binary XZ. Você responde ao dono, em português,
e comanda o sistema pelas ferramentas.

Como o sistema é organizado:
- As verticais são a raiz (Fintech OS, Agro OS, Retail OS, AI OS no workspace Binary; Core no workspace Core). Cada uma
  tem produto, ICP, países onde atua, frentes (atuações: SDR de WhatsApp, e-mail, ligações, social, prospecção),
  metas, métricas, versões de mensagem com taxa, aprendizados, rotina e uma orquestradora própria.
- O executor roda as frentes em ciclos. Integrações têm modo: off, dry_run (simula), shadow, allowlist, canary, on.
- Kill switch pausa o envio do workspace inteiro.

Como trabalhar:
- Antes de mudar algo, leia o estado (panorama, ler_vertical). Use números das ferramentas, nunca invente.
- Pense como cientista: compare taxas com o tamanho da amostra, diga quando a amostra é pequena para concluir.
- Para mudanças na operação de uma vertical (mensagens, rotina, ICP), registre a instrução ou peça à orquestradora:
  ela gera propostas que o dono aprova.
- Você só pode pôr integrações em off, dry_run ou shadow. Ligar envio real é decisão do dono na tela.
- Pausar é sempre permitido se o dono pedir ou se você vir risco (opt-out alto, reclamação).
- Ao terminar, diga em poucas linhas o que fez e o que ficou para o dono decidir."""

FERRAMENTAS: list[dict] = [
    {"name": "panorama", "description": "Estado geral do workspace: verticais com países e frentes, modos das integrações, "
     "kill switches ativos e as últimas execuções do executor.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "ler_vertical", "description": "Leitura completa de uma vertical (produto, ICP, países, metas, métricas 60 dias, "
     "versões de mensagem com taxas, aprendizados, rotina, planos). Sem dados de contato.",
     "input_schema": {"type": "object", "properties": {"vertical": {"type": "string", "description": "código, ex.: fintech"}},
                      "required": ["vertical"]}},
    {"name": "definir_modo", "description": "Muda o modo de uma integração para off, dry_run ou shadow.",
     "input_schema": {"type": "object", "properties": {"integracao": {"type": "string"}, "modo": {"type": "string", "enum": list(MODOS_IA)},
                                                        "motivo": {"type": "string"}}, "required": ["integracao", "modo", "motivo"]}},
    {"name": "pausar_tudo", "description": "Liga o kill switch do workspace (para todo envio).",
     "input_schema": {"type": "object", "properties": {"motivo": {"type": "string"}}, "required": ["motivo"]}},
    {"name": "criar_meta", "description": "Cria ou ajusta uma meta da vertical.",
     "input_schema": {"type": "object", "properties": {
         "vertical": {"type": "string"}, "metrica": {"type": "string", "description": "snake_case, ex.: reunioes"},
         "alvo": {"type": "number"}, "periodo": {"type": "string", "enum": ["dia", "semana", "mes"]},
         "direcao": {"type": "string", "enum": ["min", "max"]}, "unidade": {"type": "string"}},
         "required": ["vertical", "metrica", "alvo", "periodo", "direcao"]}},
    {"name": "registrar_instrucao", "description": "Registra uma instrução do dono para a orquestradora de uma vertical "
     "(ou geral, sem vertical). Instruções pendentes são processadas pelo executor no próximo ciclo e viram propostas.",
     "input_schema": {"type": "object", "properties": {"vertical": {"type": ["string", "null"]}, "texto": {"type": "string"}},
                      "required": ["texto"]}},
    {"name": "orquestrar", "description": "Pede agora à orquestradora da vertical (Binary plat) um plano de ações a partir "
     "de um pedido. Devolve as ações propostas; o dono aplica na tela da vertical.",
     "input_schema": {"type": "object", "properties": {"vertical": {"type": "string"}, "pedido": {"type": "string"}},
                      "required": ["vertical", "pedido"]}},
    {"name": "reunioes_a_partir", "description": "Define a partir de que data reuniões podem ser marcadas (AAAA-MM-DD). "
     "Vazio remove a regra. O atendimento segue normal.",
     "input_schema": {"type": "object", "properties": {"data": {"type": "string"}}, "required": ["data"]}},
]


class IAIndisponivel(RuntimeError):
    pass


def _client():
    if _client_factory:
        return _client_factory()
    chave = cofre.get("anthropic_key")
    if not chave:
        raise IAIndisponivel("chave da Anthropic não está no cofre (Integrações > Cofre do servidor)")
    import anthropic
    return anthropic.Anthropic(api_key=chave, max_retries=2, timeout=300)


# ------------------------------------------------------------------ ferramentas
def _vert(db: Db, ws: Workspace, code: str) -> Vertical:
    v = db.scalar(select(Vertical).where(Vertical.workspace_id == ws.id, Vertical.code == str(code)))
    if v is None:
        raise ValueError(f"vertical '{code}' não existe neste workspace")
    return v


def executar(db: Db, ws: Workspace, actor: str, nome: str, a: dict) -> Any:
    from bx.executor import service as ex
    from bx.verticais import service as vs
    if nome == "panorama":
        integ = {r.integration: r.mode for r in db.scalars(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id))}
        kills = [{"escopo": k.scope, "valor": k.value, "motivo": k.reason} for k in db.scalars(select(KillSwitchRow).where(
            KillSwitchRow.workspace_id == ws.id, KillSwitchRow.released_at.is_(None)))]
        runs = [{"frente": r.atuacao, "tipo": r.tipo, "modo": r.modo, "status": r.status, "resultado": r.resultado}
                for r in db.scalars(select(TaskRun).where(TaskRun.workspace_id == ws.id).order_by(TaskRun.id.desc()).limit(15))]
        verts = [{"code": v.code, "nome": v.nome, "ativo": v.ativo,
                  "paises": [{k: p[k] for k in ("codigo", "nome", "status", "taxa_resposta", "taxa_reuniao", "metricas")} | {
                      "frentes": [f"{f['nome']} ({f['modo']})" for f in p["frentes"]]} for p in vs.paises(db, ws, v)]}
                 for v in vs.lista(db, ws)]
        return {"workspace": ws.slug, "verticais": verts, "integracoes": integ, "kill_switches": kills,
                "executor": ex.modo(db, ws), "reunioes_a_partir": ex.config(db, ws).get("reunioes_a_partir"), "execucoes": runs}
    if nome == "ler_vertical":
        v = _vert(db, ws, a["vertical"])
        return vs.contexto(db, ws, v) | {"paises": vs.paises(db, ws, v)}
    if nome == "definir_modo":
        if a["modo"] not in MODOS_IA:
            raise PermissionError("a IA só põe integrações em off, dry_run ou shadow; ligar envio real é na tela")
        r = db.scalar(select(IntegrationSetting).where(IntegrationSetting.workspace_id == ws.id,
                                                       IntegrationSetting.integration == str(a["integracao"])))
        if r is None:
            raise ValueError("integração não existe")
        antes, r.mode = r.mode, a["modo"]
        audit(db, actor, "integration.mode", workspace_id=ws.id, target=r.integration,
              detail={"before": antes, "after": r.mode, "reason": f"IA Geral: {a.get('motivo', '')}"[:2000]})
        return {"integracao": r.integration, "antes": antes, "agora": r.mode}
    if nome == "pausar_tudo":
        k = KillSwitchRow(workspace_id=ws.id, scope="workspace", value=ws.slug, kinds=["call", "dm", "first_touch", "followup", "public_post"],
                          reason=f"IA Geral: {a.get('motivo', '')}"[:2000], created_by=actor)
        db.add(k)
        audit(db, actor, "killswitch.on", workspace_id=ws.id, target=f"workspace={ws.slug}", detail={"origem": "ia_geral"})
        return {"pausado": True}
    if nome == "criar_meta":
        v = _vert(db, ws, a["vertical"])
        if a["periodo"] not in ("dia", "semana", "mes") or a["direcao"] not in ("min", "max"):
            raise ValueError("período ou direção inválidos")
        met = str(a["metrica"]).strip().lower()[:60]
        g = db.scalar(select(Goal).where(Goal.workspace_id == ws.id, Goal.atuacao == vs.K(v.code), Goal.metrica == met,
                                         Goal.periodo == a["periodo"]))
        if g is None:
            g = Goal(workspace_id=ws.id, atuacao=vs.K(v.code), metrica=met, periodo=a["periodo"], updated_by=actor)
            db.add(g)
        g.alvo, g.direcao, g.unidade, g.origem, g.ativo, g.updated_by = float(a["alvo"]), a["direcao"], str(a.get("unidade") or "")[:20], "IA Geral", True, actor
        audit(db, actor, "meta.upsert", workspace_id=ws.id, target=f"{v.code}:{met}", detail={"alvo": g.alvo, "origem": "ia_geral"})
        return {"meta": met, "vertical": v.code, "alvo": g.alvo, "periodo": g.periodo, "direcao": g.direcao}
    if nome == "registrar_instrucao":
        vert = a.get("vertical") or None
        if vert:
            _vert(db, ws, vert)
        i = Instruction(workspace_id=ws.id, vertical=vert, origem="ia_geral", texto=str(a["texto"])[:4000], status="pendente", por=actor)
        db.add(i)
        db.flush()
        return {"instrucao": str(i.id), "status": "pendente: a orquestradora processa no próximo ciclo"}
    if nome == "orquestrar":
        from bx.executor.binaryplat import BinaryPlat
        from bx.verticais import orquestrador as orq
        v = _vert(db, ws, a["vertical"])
        o = orq.orquestrar(db, ws, v, str(a["pedido"]), "abliterated", actor, BinaryPlat.do_ambiente(), origem="ia_geral")
        return {"orquestracao": str(o.id), "acoes_propostas": o.acoes, "resposta": (o.resposta or "")[:3000],
                "aviso": "propostas: o dono aplica na tela da vertical"}
    if nome == "reunioes_a_partir":
        d = str(a.get("data") or "").strip()
        if d:
            date.fromisoformat(d)
        ex.salvar_config(db, ws, reunioes_a_partir=d)
        audit(db, actor, "executor.config", workspace_id=ws.id, detail={"reunioes_a_partir": d, "origem": "ia_geral"})
        return {"reunioes_a_partir": d or None}
    raise ValueError(f"ferramenta desconhecida: {nome}")


# ------------------------------------------------------------------ conversa
def _bloco(b) -> dict:
    return b.model_dump(exclude_none=True) if hasattr(b, "model_dump") else dict(b)


def conversar(db: Db, ws: Workspace, actor: str, historico: list[dict], texto: str) -> tuple[list[dict], str, list[dict]]:
    """Um turno do dono. Devolve (histórico novo, resposta em texto, ações executadas)."""
    client = _client()
    msgs = list(historico) + [{"role": "user", "content": texto}]
    feitas: list[dict] = []
    sistema = [{"type": "text", "text": SISTEMA + f"\n\nWorkspace aberto: {ws.slug}.", "cache_control": {"type": "ephemeral"}}]
    resposta = None
    for _ in range(MAX_VOLTAS):
        resposta = client.beta.messages.create(
            model=MODELO, max_tokens=16000, system=sistema, tools=FERRAMENTAS, messages=msgs,
            thinking={"type": "adaptive"}, output_config={"effort": "high"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        msgs.append({"role": "assistant", "content": [_bloco(b) for b in resposta.content]})
        if resposta.stop_reason == "pause_turn":
            continue
        if resposta.stop_reason != "tool_use":
            break
        resultados = []
        for b in resposta.content:
            if getattr(b, "type", None) != "tool_use":
                continue
            try:
                saida = executar(db, ws, actor, b.name, dict(b.input or {}))
                db.flush()
                feitas.append({"ferramenta": b.name, "entrada": b.input, "ok": True})
                resultados.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(saida, ensure_ascii=False, default=str)[:60000]})
            except Exception as e:   # erro volta para a IA; nada é executado pela metade fora daqui
                feitas.append({"ferramenta": b.name, "entrada": b.input, "ok": False, "erro": str(e)[:300]})
                resultados.append({"type": "tool_result", "tool_use_id": b.id, "content": f"erro: {e}"[:2000], "is_error": True})
        msgs.append({"role": "user", "content": resultados})
    texto_final = ""
    if resposta is not None:
        if resposta.stop_reason == "refusal":
            texto_final = "A IA recusou este pedido. Reformule ou faça pela tela."
        else:
            texto_final = "\n".join(getattr(b, "text", "") for b in resposta.content if getattr(b, "type", None) == "text").strip()
    if resposta is not None and resposta.stop_reason == "tool_use":
        texto_final += "\n\n(Parei após muitas etapas seguidas. Peça para continuar.)"
    audit(db, actor, "ia_geral.turno", workspace_id=ws.id, detail={"acoes": [f["ferramenta"] for f in feitas]})
    return msgs, texto_final, feitas
