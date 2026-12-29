"""Binary plat dentro da IA Geral: saldo, modelos, prompts, RAG (coleções/arquivos/busca), presets e o agente da plat.

Leituras e escritas leves (criar prompt, criar coleção, subir texto) rodam direto; instalar preset e rodar o agente
da plat viram proposta (cartão com Aprovar). A carteira do agente nunca é liberada. Só workspaces autorizados
(ia_geral_binary_workspaces) mandam dados à Binary plat: o Core não, sem governança explícita."""
from __future__ import annotations

import base64
from typing import Any

from bx.db.models import Workspace

ACOES = ("saldo", "modelos", "prompts", "prompt_ver", "prompt_criar", "prompt_gerar", "colecoes", "colecao_criar",
         "arquivos", "arquivo_adicionar", "rag_buscar", "presets", "perguntar_modelo", "pesquisar_web", "tarefa_ver", "tarefas")
PROPOSTAS = ("instalar_preset_plat", "agente_plat")

FERRAMENTA = {
    "name": "binary_plat",
    "description": "Binary plat (modelos obliterados, prompts, base RAG, presets). acao: saldo {}; modelos {}; prompts {}; "
                   "prompt_ver {id}; prompt_criar {nome, conteudo, descricao?, colecoes?}; prompt_gerar {descricao, salvar?, nome?}; "
                   "colecoes {}; colecao_criar {nome, descricao?}; arquivos {colecao}; arquivo_adicionar {colecao, nome, texto | anexo_id}; "
                   "rag_buscar {consulta, colecoes?, top_k?} (sem colecoes = todas); presets {}; "
                   "perguntar_modelo {modelo, pergunta, sistema?}; pesquisar_web {objetivo} (agente da plat só com o navegador, "
                   "sem conectores: roda em segundo plano e devolve o id da tarefa); tarefa_ver {id}; tarefas {}. "
                   "Usar os CONECTORES que o dono ligou na plat (Gmail, Drive, Slack, CRM...) e instalar preset: use propor "
                   "(agente_plat com usar_conectores=true).",
    "input_schema": {"type": "object", "properties": {"acao": {"type": "string", "enum": list(ACOES)},
                                                      "argumentos": {"type": "object"}}, "required": ["acao"]},
}


def permitido(ws: Workspace) -> bool:
    from bx.settings import get_settings
    return ws.slug in {x.strip() for x in get_settings().ia_geral_binary_workspaces.split(",") if x.strip()}


def _plat(ws: Workspace):
    from bx.executor.binaryplat import BinaryPlat
    if not permitido(ws):
        raise PermissionError("este workspace não manda dados à Binary plat (governança do Core)")
    p = BinaryPlat.do_ambiente()
    if p is None:
        raise RuntimeError("chave da Binary plat não está no cofre")
    return p


def _lista(d: Any, *chaves: str) -> list:
    if isinstance(d, list):
        return d
    for k in chaves + ("data", "items", "results"):
        if isinstance(d, dict) and isinstance(d.get(k), list):
            return d[k]
    return []


def _colecoes(p) -> list[dict]:
    return [{"id": str(c.get("id")), "nome": c.get("name"), "descricao": (c.get("description") or "")[:200],
             "arquivos": c.get("files_count") or c.get("file_count")} for c in _lista(p._req("GET", "/rag/collections"), "collections")]


def _colecao_id(p, ref: str) -> str:
    ref = str(ref or "").strip()
    for c in _colecoes(p):
        if ref in (c["id"], c["nome"]):
            return c["id"]
    raise ValueError(f"coleção não encontrada: {ref[:60]}")


def executar(ws: Workspace, acao: str, a: dict, anexos: list | None = None) -> Any:
    from bx.executor.binaryplat import mascarar
    p = _plat(ws)
    a = a or {}
    if acao == "saldo":
        return p._req("GET", "/balance")
    if acao == "modelos":
        return [{"id": m.get("id"), "nome": m.get("name") or m.get("id"), "tipo": m.get("type") or m.get("kind"),
                 "preco": m.get("pricing") or m.get("price")} for m in _lista(p._req("GET", "/models"), "models")][:80]
    if acao == "prompts":
        return [{"id": str(x.get("id")), "nome": x.get("name"), "descricao": (x.get("description") or "")[:160]}
                for x in _lista(p._req("GET", "/prompts"), "prompts")][:100]
    if acao == "prompt_ver":
        d = p._req("GET", f"/prompts/{a['id']}")
        d = d.get("prompt", d)
        return {"id": str(d.get("id")), "nome": d.get("name"), "conteudo": (d.get("content") or "")[:12000]}
    if acao == "prompt_criar":
        cols = [_colecao_id(p, c) for c in (a.get("colecoes") or [])][:20]
        pid = p.salvar_prompt(str(a["nome"]), mascarar(str(a["conteudo"])), str(a.get("descricao") or ""), cols)
        return {"prompt": pid, "nome": a["nome"]}
    if acao == "prompt_gerar":
        d = p._req("POST", "/prompts/generate", json={"description": mascarar(str(a["descricao"]))[:8000], "language": "pt-BR",
                                                      "save": bool(a.get("salvar")), "name": (str(a.get("nome") or "")[:120] or None),
                                                      "max_tokens": 4000, "stream": False})
        return {"prompt": (d.get("content") or d.get("prompt") or d.get("text") or "")[:12000] if isinstance(d, dict) else str(d)[:12000],
                "salvo": d.get("id") if isinstance(d, dict) else None}
    if acao == "colecoes":
        return _colecoes(p)
    if acao == "colecao_criar":
        return {"colecao": p.colecao(str(a["nome"])[:120], str(a.get("descricao") or ""))}
    if acao == "arquivos":
        cid = _colecao_id(p, a["colecao"])
        return [{"id": str(f.get("id")), "nome": f.get("filename") or f.get("name"), "tamanho": f.get("size")}
                for f in _lista(p._req("GET", f"/rag/collections/{cid}/files"), "files")][:200]
    if acao == "arquivo_adicionar":
        cid = _colecao_id(p, a["colecao"])
        nome = str(a.get("nome") or "nota.md")[:120]
        if a.get("anexo_id"):
            anx = next((x for x in (anexos or []) if x.get("id") == a["anexo_id"]), None)
            if anx is None or not anx.get("texto"):
                raise ValueError("anexo não encontrado nesta conversa ou não é texto")
            texto, nome = anx["texto"], a.get("nome") or anx.get("nome") or nome
        else:
            texto = str(a.get("texto") or "")
        if len(texto) < 10:
            raise ValueError("texto vazio")
        p._req("POST", f"/rag/collections/{cid}/files",
               json={"filename": nome, "content_base64": base64.b64encode(mascarar(texto).encode()).decode()})
        return {"colecao": cid, "arquivo": nome, "caracteres": len(texto)}
    if acao == "rag_buscar":
        cols = []
        for c in a.get("colecoes") or []:
            try:
                cols.append(_colecao_id(p, c))
            except ValueError:
                pass   # nome inventado pelo modelo: busca em todas
        if not cols:
            cols = [c["id"] for c in _colecoes(p)]
        if not cols:
            return {"resultados": [], "aviso": "nenhuma coleção na plat"}
        d = p._req("POST", "/rag/search", json={"query": mascarar(str(a["consulta"]))[:4000], "collection_ids": cols,
                                                "top_k": int(min(max(int(a.get("top_k") or 6), 1), 20))})
        return {"resultados": [{"texto": str(i.get("text") or i.get("content") or "")[:1500], "arquivo": i.get("filename"),
                                "score": i.get("score")} for i in _lista(d, "results")]}
    if acao == "presets":
        return [{"slug": x.get("slug"), "nome": x.get("name"), "descricao": (x.get("description") or "")[:200]}
                for x in _lista(p._req("GET", "/presets"), "presets")][:100]
    if acao == "pesquisar_web":
        objetivo = str(a.get("objetivo") or "")
        if len(objetivo) < 10:
            raise ValueError("descreva o que pesquisar")
        return criar_tarefa(p, objetivo + "\n\nSó pesquise e leia páginas públicas: não envie, não publique, não compre nada.",
                            conectores=False, navegador=True, max_passos=a.get("max_passos"))
    if acao == "tarefa_ver":
        return ver_tarefa(p, str(a.get("id") or ""))
    if acao == "tarefas":
        d = p._req("GET", "/tarefas")
        return [{"id": t.get("id"), "status": t.get("status") or t.get("estado"), "titulo": str(t.get("mensagem") or t.get("objetivo") or "")[:80]}
                for t in _lista(d, "tarefas")][:20]
    if acao == "perguntar_modelo":
        return {"modelo": a["modelo"], "resposta": p.chat(mascarar(str(a.get("sistema") or "Responda em português.")),
                                                          str(a["pergunta"]), 2000, model=str(a["modelo"]))[:8000]}
    raise ValueError(f"ação da plat desconhecida: {acao}")


def validar_proposta(ws: Workspace, acao: str, a: dict) -> None:
    if not permitido(ws):
        raise PermissionError("este workspace não manda dados à Binary plat")
    if acao == "instalar_preset_plat" and not str(a.get("slug") or "").strip():
        raise ValueError("informe o slug do preset")
    if acao == "agente_plat":
        if len(str(a.get("objetivo") or "")) < 10:
            raise ValueError("descreva o objetivo do agente")
        if a.get("usar_carteira"):
            raise PermissionError("a carteira do agente da plat nunca é liberada pela IA Geral")


def aprovar(ws: Workspace, acao: str, a: dict) -> dict:
    from bx.executor.binaryplat import mascarar
    validar_proposta(ws, acao, a)
    p = _plat(ws)
    if acao == "instalar_preset_plat":
        return p._req("POST", f"/presets/{str(a['slug']).strip()}/install")
    return criar_tarefa(p, mascarar(str(a["objetivo"]))[:8000], conectores=bool(a.get("usar_conectores", True)),
                        navegador=bool(a.get("usar_navegador", True)), max_passos=a.get("max_passos"), modelo=a.get("modelo"))


def criar_tarefa(p, objetivo: str, conectores: bool, navegador: bool, max_passos=None, modelo=None) -> dict:
    """Agente da plat em segundo plano (/v1/tarefas): não trava o chat. Carteira sempre desligada; gasto e prazo curtos."""
    d = p._req("POST", "/tarefas", json={
        "tipo": "agente", "mensagem": objetivo[:8000], "model": modelo or None,
        "max_passos": int(min(max(int(max_passos or 30), 1), 60)), "max_horas": 2, "max_usd": 2, "max_tokens": 16000,
        "usar_conectores": bool(conectores), "usar_navegador": bool(navegador), "usar_carteira": False, "usar_documentos": True})
    tid = d.get("id") or d.get("tarefa_id") or (d.get("tarefa") or {}).get("id")
    return {"tarefa": tid, "status": d.get("status") or "criada", "conectores": bool(conectores),
            "como_acompanhar": "use binary_plat tarefa_ver {id} daqui a alguns minutos"}


def ver_tarefa(p, tid: str) -> dict:
    if not tid.strip():
        raise ValueError("informe o id da tarefa")
    d = p._req("GET", f"/tarefas/{tid.strip()}")
    texto = d.get("texto") or d.get("resposta") or d.get("resultado") or d.get("output") or ""
    return {"tarefa": tid, "status": d.get("status") or d.get("estado"), "passos": d.get("passos") or d.get("passo"),
            "custo_usd": d.get("custo_usd"), "erro": d.get("erro"), "texto": str(texto)[:6000]}


def resumo(ws: Workspace) -> dict:
    """Painel da tela: o que a plat tem agora (falhas viram aviso, nunca erro de página)."""
    out: dict = {"permitido": permitido(ws)}
    if not out["permitido"]:
        return out
    try:
        p = _plat(ws)
    except Exception as e:
        return out | {"erro": str(e)[:200]}
    for k, f in (("saldo", lambda: p._req("GET", "/balance")), ("modelos", lambda: executar(ws, "modelos", {})),
                 ("colecoes", lambda: _colecoes(p)), ("prompts", lambda: executar(ws, "prompts", {})),
                 ("presets", lambda: executar(ws, "presets", {}))):
        try:
            out[k] = f()
        except Exception as e:
            out[k] = {"erro": str(e)[:160]}
    return out
