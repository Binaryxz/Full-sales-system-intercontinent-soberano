"""Pacote de conhecimento das verticais: o que os handoffs das operações ensinam, aplicado pelo dono.

O conteúdo (preços, contratos, placares, regras de operação) é interno e NÃO fica no repositório, que é público.
O dono envia o pacote JSON pela tela (Verticais > Aplicar pacote) e ele é aplicado só no workspace dele.

Formato:
{
  "versao": "2026-12-28",
  "verticais": {
    "<code>": {
      "produto": {...}, "icp": {...},                  # troca inteiro, só se o dono não editou a vertical na tela
      "produto_listas": {"precos": [...]}, "icp_listas": {"mercados": [...]},   # acrescenta itens que faltam
      "caixas": [{"conta": 1, "caixa": 10}],
      "metas": [[metrica, alvo, periodo, direcao, unidade, origem]],
      "aprendizados": [[tipo, texto, evidencia]],
      "rotina": "markdown da rotina original",         # vira versão nova, na frente da atual
      "leituras": {"AAAA-MM-DD": {"metrica": valor}},
      "placar": {"dia": "AAAA-MM-DD", "variantes": {"<segmento>": [{"id", "env", "pos", "neg", "txt", "ativo"}]}}
    }
  },
  "instrucoes": [{"workspace": "binary", "vertical": "fintech" | null, "texto": "..."}]
}
Idempotente: reaplicar o mesmo pacote não duplica nada.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from bx.auth.core import audit
from bx.db.models import Goal, Instruction, Vertical, VerticalRoutine, Workspace
from bx.executor import service as ex

MAX_ITENS = 500


class PacoteInvalido(ValueError):
    pass


def _merge_listas(atual: dict, extra: dict) -> tuple[dict, bool]:
    novo, mudou = dict(atual or {}), False
    for k, itens in (extra or {}).items():
        if not isinstance(itens, list):
            raise PacoteInvalido(f"'{k}' precisa ser lista")
        lista = list(novo.get(k) or [])
        for x in itens:
            if x not in lista:
                lista.append(x)
                mudou = True
        novo[k] = lista
    return novo, mudou


def aplicar(db: Db, ws: Workspace, pacote: dict, actor: str) -> dict:
    from bx.verticais import importador as imp
    from bx.verticais import service as vs

    if not isinstance(pacote, dict) or not isinstance(pacote.get("verticais", {}), dict):
        raise PacoteInvalido("pacote sem 'verticais'")
    fonte = f"pacote {str(pacote.get('versao') or '')[:20]}".strip()
    n = {"produto": 0, "metas": 0, "aprendizados": 0, "rotinas": 0, "instrucoes": 0, "variantes": 0, "leituras": 0, "ignoradas": []}
    verts = {v.code: v for v in db.scalars(select(Vertical).where(Vertical.workspace_id == ws.id))}
    for code, p in pacote.get("verticais", {}).items():
        v = verts.get(code)
        if v is None:
            n["ignoradas"].append(code)   # vertical de outro workspace (ex.: Core no workspace Binary): não toca
            continue
        if not isinstance(p, dict):
            raise PacoteInvalido(f"{code}: precisa ser objeto")
        if p.get("produto") and v.updated_by == "seed" and (v.produto or {}) != p["produto"]:
            v.produto, n["produto"] = dict(p["produto"]), n["produto"] + 1
        if p.get("icp") and v.updated_by == "seed" and (v.icp or {}) != p["icp"]:
            v.icp = dict(p["icp"])
        v.produto, m1 = _merge_listas(v.produto, p.get("produto_listas"))
        v.icp, m2 = _merge_listas(v.icp, p.get("icp_listas"))
        n["produto"] += int(m1 or m2)
        if p.get("caixas"):
            cw = dict(v.chatwoot or {})
            caixas = list(cw.get("caixas") or [])
            for c in p["caixas"][:MAX_ITENS]:
                c = {"conta": int(c["conta"]), "caixa": int(c["caixa"])}
                if c not in caixas:
                    caixas.append(c)
                    n["produto"] += 1
            cw["caixas"] = caixas
            v.chatwoot = cw
        for item in (p.get("metas") or [])[:MAX_ITENS]:
            metrica, alvo, periodo, direcao, unidade, origem = item
            if periodo not in ("dia", "semana", "mes") or direcao not in ("min", "max"):
                raise PacoteInvalido(f"{code}: meta {metrica} com período/direção inválidos")
            if not db.scalar(select(Goal.id).where(Goal.workspace_id == ws.id, Goal.atuacao == vs.K(code), Goal.metrica == metrica,
                                                   Goal.periodo == periodo)):
                db.add(Goal(workspace_id=ws.id, atuacao=vs.K(code), metrica=str(metrica)[:60], periodo=periodo, alvo=float(alvo),
                            direcao=direcao, unidade=str(unidade)[:20], origem=str(origem)[:200], updated_by=actor))
                n["metas"] += 1
        for tipo, texto, ev in (p.get("aprendizados") or [])[:MAX_ITENS]:
            n["aprendizados"] += ex.aprender(db, ws, vs.K(code), str(tipo)[:30], str(texto), ev or {}, fonte, actor, peso=2.0)
        rot = str(p.get("rotina") or "").strip()
        if rot:   # entra como versão nova, na frente do que já existe: nenhuma edição do dono se perde
            tem = db.scalars(select(VerticalRoutine.texto).where(VerticalRoutine.workspace_id == ws.id, VerticalRoutine.vertical == code))
            if not any(rot in t for t in tem):
                atual = vs.rotina_atual(db, ws, code)
                vs.nova_rotina(db, ws, code, rot + (f"\n\n---\n\n{atual.texto}" if atual else ""), actor, f"rotina original da operação ({fonte})"[:200])
                n["rotinas"] += 1
        for dia, mets in list((p.get("leituras") or {}).items())[:MAX_ITENS]:
            for met, val in mets.items():
                ex.registrar_leitura(db, ws, vs.K(code), str(met)[:60], str(dia)[:10], float(val), "legado")
                n["leituras"] += 1
        pl = p.get("placar")
        if pl:
            lote = imp.Lote()
            imp._placar("placar", pl.get("variantes") or {}, lote)
            n["variantes"] += vs.aplicar_placar(db, ws, code, lote.placar, dia=pl.get("dia"))
            vs.recalcular(db, ws, code, actor)
    textos = set(db.scalars(select(Instruction.texto).where(Instruction.workspace_id == ws.id)))
    for i in (pacote.get("instrucoes") or [])[:MAX_ITENS]:
        if i.get("workspace") != ws.slug or i.get("texto") in textos:
            continue
        vert = i.get("vertical")
        if vert is not None and vert not in verts:
            continue
        db.add(Instruction(workspace_id=ws.id, vertical=vert, origem="opus", texto=str(i["texto"])[:4000], status="registrada", por=actor))
        textos.add(i["texto"])
        n["instrucoes"] += 1
    audit(db, actor, "vertical.pacote_aplicado", workspace_id=ws.id, target=fonte,
          detail={k: val for k, val in n.items() if k != "ignoradas"})
    db.flush()
    return n
