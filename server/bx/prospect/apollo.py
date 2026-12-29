"""Apollo.io: a lista de vocês (contatos e contas salvos, sequências) entra na rotina de prospecção.

- verificar(): a chave do cofre (apollo_key) vale? (sem gastar crédito)
- sincronizar(): lê contatos e contas do Apollo (só leitura) e guarda um índice no servidor para cruzar com os leads:
  quem já está no Apollo, em qual estágio, se já entrou em sequência (= já foi chamado por e-mail pelo Apollo),
  e o cargo/LinkedIn do decisor quando o Apollo tem a mesma empresa.
Telefone e e-mail ficam só como hash no índice; nada vai para o modelo de IA. Nada é escrito no Apollo.
A chave precisa ser "master" (Apollo → Settings → Integrations → API) para ler contatos."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx

from bx import cofre
from bx.policy.suppression import key_hash

API = "https://api.apollo.io/api/v1"
MAX_PAGINAS = 50          # 100 por página: até 5.000 contatos e 5.000 contas por sincronização
_http_factory = None


def _http() -> httpx.Client:
    if _http_factory:
        return _http_factory()
    return httpx.Client(timeout=httpx.Timeout(30, read=60))


def _chave() -> str:
    k = cofre.get("apollo_key")
    if not k:
        raise RuntimeError("falta a chave do Apollo no cofre (APOLLO_API_KEY)")
    return k


def _h() -> dict:
    return {"x-api-key": _chave(), "Content-Type": "application/json", "Cache-Control": "no-cache"}


def configurado() -> bool:
    return bool(cofre.get("apollo_key"))


def _erro(r: httpx.Response) -> str:
    try:
        d = r.json()
        msg = (d.get("error_details") or {}).get("message") or d.get("error") or ""
    except ValueError:
        msg = ""
    if r.status_code in (401, 403) or "API key" in msg:
        return ("o Apollo recusou a chave: gere uma chave de API master em Apollo → Settings → Integrations → API "
                "e importe no cofre como APOLLO_API_KEY")
    return f"Apollo HTTP {r.status_code} {msg[:120]}".strip()


def verificar() -> dict:
    try:
        with _http() as http:
            r = http.post(f"{API}/contacts/search", headers=_h(), json={"per_page": 1})
        if r.status_code >= 400:
            return {"ok": False, "erro": _erro(r)}
        p = r.json().get("pagination") or {}
        return {"ok": True, "contatos": p.get("total_entries")}
    except (RuntimeError, httpx.HTTPError) as e:
        return {"ok": False, "erro": str(e)[:200]}


def _paginas(http: httpx.Client, rota: str, chave: str):
    for pagina in range(1, MAX_PAGINAS + 1):
        r = http.post(f"{API}/{rota}", headers=_h(), json={"page": pagina, "per_page": 100})
        if r.status_code >= 400:
            raise RuntimeError(_erro(r))
        d = r.json()
        itens = d.get(chave) or []
        yield from itens
        tot = (d.get("pagination") or {}).get("total_pages") or 0
        if not itens or pagina >= tot:
            return


def _dominio(url: str | None) -> str | None:
    u = (url or "").lower().strip()
    if not u:
        return None
    u = u.split("://", 1)[-1].split("/", 1)[0]
    return u[4:] if u.startswith("www.") else u


def _contato(c: dict) -> dict:
    from bx.prospect.enrich import nome_base
    org = c.get("organization") or {}
    acc = c.get("account") or {}
    tels = {x.get("sanitized_number") for x in c.get("phone_numbers") or [] if x.get("sanitized_number")}
    if c.get("sanitized_phone"):
        tels.add(c["sanitized_phone"])
    camp = c.get("contact_campaign_statuses") or []
    return {
        "e": key_hash(c["email"]) if c.get("email") else None,
        "t": sorted({key_hash(t) for t in tels}),
        "org": nome_base(c.get("organization_name") or org.get("name") or acc.get("name") or ""),
        "dom": _dominio(org.get("primary_domain") or org.get("website_url") or acc.get("domain")),
        "nome": (c.get("name") or "").strip()[:120], "cargo": (c.get("title") or "")[:120],
        "linkedin": c.get("linkedin_url"),
        "sequencia": bool(c.get("emailer_campaign_ids") or camp),
        "ultimo": c.get("last_activity_date") or (max((x.get("added_at") or "") for x in camp) if camp else None),
        "estagio": c.get("contact_stage_id"),
    }


def sincronizar(destino) -> dict:
    """Lê a lista do Apollo e grava o índice em `destino` (Path). Só leitura no Apollo."""
    from bx.prospect.enrich import nome_base
    with _http() as http:
        contatos = [_contato(c) for c in _paginas(http, "contacts/search", "contacts")]
        contas = [{"org": nome_base(a.get("name") or ""), "dom": _dominio(a.get("domain") or a.get("website_url")),
                   "estagio": a.get("account_stage_id")} for a in _paginas(http, "accounts/search", "accounts")]
    idx = {"sync_em": datetime.now(timezone.utc).isoformat(timespec="seconds"), "contatos": contatos, "contas": contas}
    tmp = destino.with_suffix(".tmp")
    tmp.write_text(json.dumps(idx, ensure_ascii=False))
    tmp.replace(destino)
    return {"contatos": len(contatos), "contas": len(contas), "em_sequencia": sum(c["sequencia"] for c in contatos)}
