"""Mudança de código pedida no chat: vira tarefa no GitHub, um agente programador abre um PR, o dono revisa e aceita.

Nada vai direto para a branch que o Flux publica. Caminho:
1. a IA Geral propõe `mudar_codigo` com o pedido detalhado;
2. o dono clica Aprovar no chat: o servidor abre uma issue no repositório com o pedido e a etiqueta `claude`;
3. o workflow `.github/workflows/claude.yml` (Claude Code Action) lê a issue, implementa, roda os testes e abre um PR;
4. o dono revisa e aceita o PR; o Flux publica sozinho em até 5 minutos.

Chaves no cofre: `github_token` (token de acesso do GitHub com permissão de issues no repositório) e, opcional,
`github_repo` (dono/nome; padrão: este repositório). O workflow precisa do segredo CLAUDE_CODE_OAUTH_TOKEN no GitHub.
"""
from __future__ import annotations

import os
import re

import httpx

from bx import cofre

API = "https://api.github.com"
REPO_PADRAO = "binaryxz/full-sales-system-intercontinent-soberano"
_http_factory = None


def repo() -> str:
    r = (cofre.get("github_repo") or REPO_PADRAO).strip()
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+", r):
        raise ValueError("github_repo inválido no cofre (use dono/nome)")
    return r


def _cli() -> httpx.Client:
    tok = cofre.get("github_token")
    if not tok:
        raise RuntimeError("falta o token do GitHub no cofre (Integrações > Cofre do servidor > GitHub · token)")
    h = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
         "User-Agent": "bxsales"}
    if _http_factory:
        return _http_factory(h)
    return httpx.Client(timeout=30, headers=h, verify=os.environ.get("SSL_CERT_FILE") or True)


def validar(args: dict) -> None:
    if len(str(args.get("pedido", "")).strip()) < 30:
        raise ValueError("descreva a mudança com detalhe (o que fazer, onde aparece, como saber que funcionou)")


def abrir_tarefa(args: dict, actor: str, ws_slug: str) -> dict:
    validar(args)
    titulo = (str(args.get("titulo") or "").strip() or str(args["pedido"]).strip().split("\n")[0])[:120]
    corpo = (f"@claude implemente este pedido do dono no bxsales (workspace `{ws_slug}`), aprovado no chat da IA Geral.\n\n"
             f"## Pedido\n{str(args['pedido']).strip()[:12000]}\n\n"
             "## Regras\n- Siga o CLAUDE.md e o padrão do código existente; escreva testes e rode `pytest` em `server/`.\n"
             "- Se mexer na interface, rode o build do `web/` e inclua o `web/dist` no PR.\n"
             "- Nunca coloque chaves, dados de clientes ou números de telefone no código.\n"
             "- Abra um PR; não faça merge. Quem aceita é o dono.\n\n"
             f"_Aprovado por {actor.split('@')[0]} no bxsales._")
    with _cli() as c:
        r = c.post(f"{API}/repos/{repo()}/issues", json={"title": f"[IA Geral] {titulo}", "body": corpo, "labels": ["claude"]})
        if r.status_code >= 400:
            raise RuntimeError(f"GitHub recusou: HTTP {r.status_code} {r.text[:200]}")
        d = r.json()
    return {"tarefa": d.get("number"), "link": d.get("html_url"),
            "proximo": "o agente programador abre um PR em alguns minutos; revise e aceite no GitHub para publicar"}


def andamento(limite: int = 10) -> list[dict]:
    """Tarefas abertas pela IA Geral e os PRs ligados a elas (só leitura)."""
    with _cli() as c:
        r = c.get(f"{API}/repos/{repo()}/issues", params={"labels": "claude", "state": "all", "per_page": min(limite, 30)})
        if r.status_code >= 400:
            raise RuntimeError(f"GitHub recusou: HTTP {r.status_code} {r.text[:200]}")
        return [{"numero": i["number"], "titulo": i["title"][:140], "estado": i["state"], "link": i["html_url"],
                 "e_pr": "pull_request" in i, "comentarios": i.get("comments", 0)} for i in r.json()]
