"""Enriquecimento de lead pelo agente da Binary plat com navegador (`POST /v1/agente`, usar_navegador).

Mesmas regras da busca da Brave:
- vai para o agente só o que é público: razão social, fantasia, cidade/UF e, se pedido, o nome do sócio decisor
  (nunca telefone, e-mail, CPF ou conversa);
- carteira e conectores do agente ficam DESLIGADOS (usar_carteira=false, usar_conectores=false);
- cada dado só é aceito se a página de onde ele veio foi aberta pelo agente nesta chamada (fonte verificável),
  nada de agregador de CNPJ, e telefone tem de aparecer no texto que o navegador leu;
- falha da plat não derruba o lote: o lead fica marcado com o erro e segue com os dados da Receita.
"""
from __future__ import annotations

import json
import re
import time
from urllib.parse import urlparse

import httpx

from bx import cofre
from bx.prospect.enrich import FUNC, Lead, _telefones, bloqueado, nome_base
from bx.prospect.phone import validar

_http_factory = None   # testes trocam
TETO_S = 420            # até 7 min por empresa (a plat leva ~30 s por passo)


def _url_chave() -> tuple[str, str | None]:
    from bx.settings import get_settings
    s = get_settings()
    url = (cofre.get("binary_plat_url") or s.binary_plat_url).rstrip("/")
    k = s.binary_plat_key.get_secret_value() if s.binary_plat_key else cofre.get("binary_plat_key")
    return url, k


def disponivel() -> bool:
    return bool(_url_chave()[1]) and (cofre.get("plat_navegador") or "on") != "-"


_OBJ = """Você é um pesquisador de empresas brasileiras. Use o NAVEGADOR para achar dados PÚBLICOS e COMERCIAIS da empresa abaixo.
Empresa: {nome} (razão social: {razao}). Cidade: {lugar}.{decisor}
Procure: 1) site oficial (domínio próprio, não agregador de CNPJ); 2) telefone ou WhatsApp COMERCIAL publicado no site
ou em página oficial; 3) página da empresa no LinkedIn e a faixa de funcionários; {busca_decisor}
Se a busca do Google pedir consentimento de cookies, use outro buscador. Não invente: se não achar, deixe null.
Responda SÓ um JSON, sem texto em volta:
{{"site_oficial": url|null, "fonte_site": url|null, "telefone_comercial": "texto"|null, "fonte_telefone": url|null,
 "whatsapp_publico": "texto"|null, "fonte_whatsapp": url|null, "linkedin_empresa": url|null, "funcionarios": "11-50"|null,
 "linkedin_decisor": url|null}}"""


def _eventos(http, url: str, chave: str, corpo: dict) -> list[dict]:
    evs: list[dict] = []
    with http.stream("POST", f"{url}/agente", json=corpo, timeout=httpx.Timeout(30, read=240),
                     headers={"Authorization": f"Bearer {chave}", "x-api-key": chave, "Accept": "text/event-stream"}) as r:
        if r.status_code != 200:
            raise RuntimeError(f"plat respondeu HTTP {r.status_code}")
        fim = time.monotonic() + TETO_S
        for linha in r.iter_lines():
            if time.monotonic() > fim:   # teto por empresa: o que já foi lido vale, o resto fica para depois
                evs.append({"cortado": True})
                break
            if not linha.startswith("data: ") or linha.strip() == "data: [DONE]":
                continue
            try:
                evs.append(json.loads(linha[6:]))
            except ValueError:
                continue
    return evs


def _json_final(evs: list[dict]) -> dict:
    textos = [str(e.get("resposta") or e.get("texto") or "") for e in evs
              if (e.get("resposta") or e.get("texto")) and not str(e.get("texto") or "").startswith("CHAMAR")]
    for t in reversed(textos):
        for m in reversed(list(re.finditer(r"\{.*\}", t, re.S))):
            try:
                d = json.loads(m.group(0))
                if isinstance(d, dict):
                    return d
            except ValueError:
                continue
    return {}


def _nu(u: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", (u or "").strip()).rstrip("/").lower()


def _visto(u: str, abertas: dict, lido: str) -> bool:
    n = _nu(u)
    return bool(n) and (any(_nu(a) == n for a in abertas) or n in lido.lower())


def _host(u: str | None) -> str:
    return (urlparse(u or "").hostname or "").lower().removeprefix("www.")


_LI_EMPRESA = re.compile(r"https?://(?:[a-z]{2,3}\.)?(?:www\.)?linkedin\.com/company/[A-Za-z0-9_\-%.]+")


def _das_paginas(out: dict, abertas: dict, alvo: str, max_funcionarios: int | None) -> None:
    """O agente às vezes navega até o fim dos passos sem escrever a resposta: aproveita o que o navegador leu.
    Só usa páginas abertas nesta chamada; site = domínio próprio que tem o nome da empresa no endereço."""
    if not alvo:
        return
    chave = alvo[:6]
    for u, texto in abertas.items():
        h = _host(u)
        if not h or bloqueado(u) or "linkedin.com" in h:
            continue
        if not out["site_oficial"] and chave in re.sub(r"[^a-z0-9]", "", h):
            p = urlparse(u)
            out["site_oficial"], out["fontes"]["site_oficial"] = f"{p.scheme}://{p.hostname}", u
        if out["site_oficial"] and _host(out["site_oficial"]) == h and not out["telefone_comercial"]:
            tels = _telefones(texto)
            if tels:
                out["telefone_comercial"], out["fontes"]["telefone_comercial"] = tels[0], u
    if not out["linkedin_empresa"]:
        for u, texto in abertas.items():
            for m in _LI_EMPRESA.finditer(f"{u} {texto}"):
                if chave in re.sub(r"[^a-z0-9]", "", m.group(0).lower().split("/company/")[-1]):
                    out["linkedin_empresa"], out["fontes"]["linkedin_empresa"] = m.group(0), u
                    f = FUNC.search(texto)
                    if f and not out["porte_linkedin"] and "linkedin.com" in _host(u):
                        lo, hi = (int(re.sub(r"\D", "", g) or 0) for g in f.groups())
                        out["porte_linkedin"] = f"{lo}-{hi}"
                        if max_funcionarios:
                            out["porte_ate_limite"] = "sim" if hi <= max_funcionarios else ("nao" if lo > max_funcionarios else "provavel")
                    break
            if out["linkedin_empresa"]:
                break


def investigar_agente(lead: Lead, max_funcionarios: int | None = None, buscar_decisor: bool = True, http=None) -> dict:
    out: dict = {"site_oficial": None, "telefone_comercial": None, "whatsapp_publico": None, "linkedin_empresa": None,
                 "linkedin_decisor": None, "porte_linkedin": None, "porte_ate_limite": None, "fontes": {}, "via": "plat_navegador"}
    url, chave = _url_chave()
    if not chave:
        out.update(confianca="baixa", motivo="sem chave da Binary plat")
        return out
    nome = lead.nome_fantasia or lead.razao_social
    obj = _OBJ.format(nome=nome, razao=lead.razao_social, lugar=" / ".join(x for x in (lead.municipio, lead.uf) if x) or "Brasil",
                      decisor=f" Sócio decisor: {lead.decisor}." if (buscar_decisor and lead.decisor) else "",
                      busca_decisor="4) o perfil do LinkedIn do sócio decisor (só o perfil profissional)." if (buscar_decisor and lead.decisor) else "")
    corpo = {"objetivo": obj, "max_passos": 10, "max_tokens": 1500, "usar_navegador": True,
             "usar_conectores": False, "usar_carteira": False}
    http = http or (_http_factory() if _http_factory else httpx.Client())
    try:
        evs = _eventos(http, url, chave, corpo)
    except Exception as e:   # noqa: BLE001
        out.update(confianca="baixa", motivo=f"agente da plat falhou: {type(e).__name__}: {str(e)[:120]}")
        return out
    abertas: dict[str, str] = {}   # url aberta pelo navegador -> texto lido
    for e in evs:
        u = (e.get("args") or {}).get("url") if isinstance(e.get("args"), dict) else None
        if u and e.get("resultado") is not None:
            abertas[u] = str(e.get("resultado"))[:200_000]
    hosts = {_host(u) for u in abertas}
    lido = "\n".join(abertas.values())
    d = _json_final(evs)
    out["passos"] = max((int(e.get("passo") or 0) for e in evs), default=0)

    def de_fonte(campo_url: str | None, fonte: str | None) -> str | None:
        for u in (fonte, campo_url):
            if u and u in abertas:
                return u
            if u and _host(u) in hosts:
                return next(a for a in abertas if _host(a) == _host(u))
        return None

    site = d.get("site_oficial")
    if site and not bloqueado(site) and (f := de_fonte(site, d.get("fonte_site"))):
        p = urlparse(site)
        alvo = nome_base(nome)
        if p.scheme in ("http", "https") and p.hostname and (alvo[:5] in re.sub(r"[^a-z0-9]", "", p.hostname) or
                                                              alvo[:8] in re.sub(r"[^a-z0-9]", "", abertas[f].lower())):
            out["site_oficial"], out["fontes"]["site_oficial"] = f"{p.scheme}://{p.hostname}", f
    for campo, fonte in (("telefone_comercial", "fonte_telefone"), ("whatsapp_publico", "fonte_whatsapp")):
        bruto = d.get(campo)
        f = de_fonte(None, d.get(fonte)) if bruto else None
        if not bruto or not f or bloqueado(f):
            continue
        digitos = re.sub(r"\D", "", str(bruto))[-8:]
        if len(digitos) < 8 or digitos not in re.sub(r"\D", "", abertas[f]):
            continue   # o número tem de estar na página que o navegador leu
        if campo == "telefone_comercial":
            tels = _telefones(str(bruto))
            if tels:
                out[campo], out["fontes"][campo] = tels[0], f
        else:
            v = validar(str(bruto))
            if v["status"] == "valido":
                out[campo], out["fontes"][campo] = v["e164"], f
    li = d.get("linkedin_empresa")
    if li and "linkedin.com/company/" in li and _visto(li, abertas, lido):
        out["linkedin_empresa"], out["fontes"]["linkedin_empresa"] = li, li
        m = FUNC.search(f"{d.get('funcionarios') or ''} employees")
        if m:
            lo, hi = (int(re.sub(r"\D", "", g) or 0) for g in m.groups())
            out["porte_linkedin"] = f"{lo}-{hi}"
            if max_funcionarios:
                out["porte_ate_limite"] = "sim" if hi <= max_funcionarios else ("nao" if lo > max_funcionarios else "provavel")
    ld = d.get("linkedin_decisor")
    if buscar_decisor and lead.decisor and ld and "linkedin.com/in/" in ld and _visto(ld, abertas, lido):
        out["linkedin_decisor"], out["fontes"]["linkedin_decisor"] = ld, ld
    _das_paginas(out, abertas, nome_base(nome), max_funcionarios)
    achou = sum(bool(out[k]) for k in ("site_oficial", "telefone_comercial", "whatsapp_publico", "linkedin_empresa"))
    out["confianca"] = "media" if out["site_oficial"] and achou >= 2 else ("baixa" if achou else "nenhuma")
    out["paginas_abertas"] = len(abertas)
    if not abertas:
        out["motivo"] = "o navegador da plat não abriu nenhuma página"
    return out
