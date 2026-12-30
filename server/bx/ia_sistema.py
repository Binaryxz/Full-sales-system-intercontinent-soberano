"""A IA Geral chamando qualquer função do bxsales (a mesma API das telas), com o papel do próprio dono.

Três faixas, decididas aqui no servidor e não pelo modelo:
- leitura (GET): executa na hora, com as permissões de quem está conversando;
- escrita de dado interno e reversível (concorrentes, metas, instruções, ICP, rodar screening...): executa na hora;
- todo o resto que escreve vira proposta: só roda quando o dono clica Aprovar (aí, com o papel dele).
E uma lista que nunca roda pela IA, nem aprovada: cofre, senha, tokens, soltar kill switch, ligar envio real ('on'),
aprovar envio/post/plano do executor e a própria IA Geral. Essas continuam sendo ação humana na tela.
"""
from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from bx.auth.core import COOKIE, CSRF_HEADER, token_hash
from bx.db.models import Session as Sessao, User, Workspace

_app = None   # testes podem injetar

METODOS = ("GET", "POST", "PUT", "PATCH", "DELETE")

# escrita direta: dado interno, reversível, sem tocar o mundo
DIRETAS = [
    r"radar/competitors", r"radar/competitors/[^/]+", r"radar/competitors/[^/]+/(sources|sources/[^/]+|check|analysis)",
    r"radar/competitors/[^/]+/capabilities/[^/]+", r"radar/capabilities/[^/]+",
    r"instrucoes", r"executor/metas", r"executor/metas/[^/]+", r"executor/aprendizados", r"executor/leituras",
    r"verticais/[^/]+/metas", r"verticais/[^/]+/metas/[^/]+", r"verticais/[^/]+/aprendizados", r"verticais/[^/]+/recalcular",
    r"prospect/icp", r"prospect/enriquecer", r"screening/rodar", r"scanner/rodar", r"receita/baixar", r"apollo/sincronizar", r"apollo/verificar",
]
# nunca pela IA (nem com aprovação)
PROIBIDAS = [
    r"ia-geral(/.*)?", r"executor/tokens(/.*)?", r"kill-switches/[^/]+/release", r"executor/outbox/.*", r"executor/envio",
    r"executor/planos/[^/]+/decisao", r"social/posts/[^/]+/decisao", r"social/agente/[^/]+/(publicado|instagram|imagem)", r"social/instagram/contas", r"prospect/leads/[^/]+/decisao", r"ai/tools/.*",
    r"catalog/[^/]+/decision", r"members(/.*)?", r"audit(/.*)?",
]


def _casa(padroes: list[str], caminho: str) -> bool:
    return any(re.fullmatch(p, caminho) for p in padroes)


def normalizar(ws: Workspace, metodo: str, caminho: str) -> tuple[str, str]:
    metodo = str(metodo or "GET").upper()
    if metodo not in METODOS:
        raise ValueError(f"método inválido: {metodo}")
    c = str(caminho or "").strip().split("?")[0].split("#")[0]
    q = str(caminho or "").partition("?")[2]
    for pref in ("/api/w/" + ws.slug + "/", "api/w/" + ws.slug + "/", "/w/" + ws.slug + "/", "w/" + ws.slug + "/", "/"):
        if c.startswith(pref):
            c = c[len(pref):]
    c = c.strip("/")
    if not c or ".." in c or not re.fullmatch(r"[A-Za-z0-9_\-./{}:@]+", c) or c.startswith(("api/", "w/")):
        raise ValueError("caminho inválido: use o caminho dentro do workspace, ex.: radar/competitors")
    return metodo, c + (f"?{q}" if q else "")


def faixa(metodo: str, caminho: str, corpo: Any = None) -> str:
    """'ler' | 'direta' | 'proposta' | 'proibida'."""
    from bx.api.deps import _SEM_CONTATO
    base = caminho.split("?")[0]
    partes = set(base.split("/"))
    if "cofre" in partes or "senha" in partes or "password" in partes:
        return "proibida"
    if metodo == "GET":
        # dado de contato (conversas, leads, contas, mídia) não vai para o modelo: mesma regra do token de API
        return "proibida" if _SEM_CONTATO & partes else "ler"
    if _casa(PROIBIDAS, base):
        return "proibida"
    if re.fullmatch(r"integrations/[^/]+", base) and '"on"' in json.dumps(corpo or {}):
        return "proibida"         # ligar envio real é sempre humano, na tela
    return "direta" if _casa(DIRETAS, base) else "proposta"


def chamar(db, ws: Workspace, actor: str, metodo: str, caminho: str, corpo: Any = None) -> dict:
    """Executa a chamada em processo, como o próprio usuário, com uma sessão de 2 minutos revogada no fim."""
    from fastapi.testclient import TestClient
    from bx.db.session import factory
    global _app
    if _app is None:
        from bx.api.app import app as _a
        _app = _a
    bruto = secrets.token_urlsafe(32)
    with factory()() as s2:            # sessão em conexão própria: a chamada interna precisa enxergá-la
        u = s2.scalar(select(User).where(User.email == actor))
        if u is None or not u.is_active:
            raise PermissionError("usuário inválido")
        sess = Sessao(token_hash=token_hash(bruto), user_id=u.id, ip="ia-geral",
                      expires_at=datetime.now(timezone.utc) + timedelta(minutes=2))
        s2.add(sess)
        s2.commit()
        sid = sess.id
    db.commit()                        # o que a IA já fez neste turno fica visível para a chamada
    try:
        c = TestClient(_app, raise_server_exceptions=False)
        c.cookies.set(COOKIE, bruto)
        r = c.request(metodo, f"/api/w/{ws.slug}/{caminho}", json=corpo if metodo != "GET" else None,
                      headers={CSRF_HEADER: "1"})
    finally:
        with factory()() as s2:
            x = s2.get(Sessao, sid)
            if x is not None:
                x.revoked_at = datetime.now(timezone.utc)
                s2.commit()
    try:
        dados = r.json()
    except ValueError:
        dados = r.text[:4000]
    if r.status_code >= 400:
        det = dados.get("detail") if isinstance(dados, dict) else dados
        raise ValueError(f"HTTP {r.status_code}: {json.dumps(det, ensure_ascii=False, default=str)[:600]}")
    return {"status": r.status_code, "dados": dados}


ROTAS = """Rotas do bxsales (caminho dentro do workspace). Ler: GET. Escrever: POST/PUT/PATCH/DELETE.
visão: GET overview | fronts | plays | rotinas | experiments | catalog | catalog/{id} | integrations | kill-switches | binary-plat
radar (concorrentes): GET radar | radar/feed | radar/status | radar/competitors/{cid} | radar/sources/{sid}/history;
  POST radar/competitors {name, website, instagram?, category?, products:[fintech|tech_ops|agro|ai|retail|sales_platform],
  markets:[br|gb|de|...], notes?, price_note?}; PATCH|DELETE radar/competitors/{cid}; POST radar/competitors/{cid}/sources {kind, url};
  POST radar/competitors/{cid}/check | /analysis; PUT radar/competitors/{cid}/capabilities/{key} {level 0-3, evidence}
verticais: GET verticais | verticais/{code} | /contexto | /logs | /versoes | /radar | /aprendizados | /rotina/{versao};
  POST verticais; PATCH verticais/{code}; POST verticais/{code}/metas | /aprendizados | /orquestrar | /recalcular | /importar;
  PUT verticais/{code}/rotina; POST verticais/{code}/ias/{papel} | /treinar | /publicar | /restaurar/{versao};
  POST verticais/{code}/orquestracoes/{oid}/aplicar; PATCH verticais/{code}/versoes/{vid}; DELETE verticais/{code}/metas/{gid}
executor: GET executor | executor/analise | executor/execucoes | executor/outbox | executor/metas | executor/planos | executor/aprendizados;
  POST executor/metas | executor/planos | executor/aprendizados | executor/leituras | executor/rodar; PUT executor/config;
  PATCH executor/aprendizados/{lid}; DELETE executor/metas/{gid}
prospecção: GET prospect; PUT prospect/icp; POST prospect/importar | prospect/enriquecer
canais: GET screening | screening/vertical/{code} | scanner | social | social/posts; POST screening/rodar | scanner/rodar | scanner/importar
governança: GET instrucoes; POST instrucoes; PATCH instrucoes/{iid}; POST instrucoes/{iid}/processar; POST kill-switches {scope: workspace|product|market|channel|agent|integration, value, reason} (pausar);
  PATCH integrations/{name} {mode: off|dry_run|shadow}
Erros 404/422 dizem o que falta: leia e corrija o caminho ou o corpo, não repita igual."""
