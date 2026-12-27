"""Enriquecimento (etapa 3): site oficial, telefone comercial público, WhatsApp comercial público, LinkedIn do decisor
e porte pelo LinkedIn, com as URLs que sustentam cada dado.

Portado de enrich_leads_gratis.py (heurísticas sobre resultados do Brave Search) + regras do agentic_enrich.py:
  * nada inventado: todo valor tem de vir de um resultado de busca desta investigação (fonte guardada);
  * nunca data broker / consulta de CPF / "achar pessoa": domínios bloqueados abaixo;
  * nunca telefone pessoal do decisor (esse campo do original foi removido de propósito);
  * a IA (opcional) só escolhe entre os resultados obtidos; URL fora deles é descartada.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlparse

import httpx

from bx.prospect.phone import validar

BRAVE = "https://api.search.brave.com/res/v1/web/search"
Search = Callable[[str], list[dict]]  # query -> [{titulo, url, resumo}]

# Agregadores de CNPJ, listas e data brokers: nunca contam como "site oficial" nem como fonte de contato.
BLOQUEADOS = ("cnpj.biz", "cnpj.info", "casadosdados", "econodata", "empresascnpj", "cnpja", "consultasocio",
              "solutudo", "telelistas", "guiamais", "apontador", "serasa", "jusbrasil", "escavador", "receitaws",
              "speedio", "sherlocker", "consultacpf", "achar", "procob", "assertiva", "facebook.com", "instagram.com",
              "linkedin.com", "glassdoor", "reclameaqui", "youtube.com", "twitter.com", "x.com", "wikipedia",
              "gov.br", "transparencia", "infomoney", "exame.com", "google.", "bing.com", "yelp", "linktr.ee")
TEL = re.compile(r"(?:\+?55[\s.-]?)?\(?([1-9]{2})\)?[\s.-]?(9?\d{4})[\s.-]?(\d{4})")
WA = re.compile(r"(?:wa\.me/|api\.whatsapp\.com/send\?phone=)(\d{10,13})")
FUNC = re.compile(r"(\d[\d,.]*)\s*[-–]\s*(\d[\d,.]*)\s*(?:employees|funcion)", re.I)
SUFIXOS = ("ltda", "sa", "eireli", "me", "epp", "inovasimples", "is", "ss", "slu")


def _norm(t: str | None) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]", "", t)


def nome_base(razao: str) -> str:
    palavras = [p for p in re.split(r"\s+", unicodedata.normalize("NFKD", razao or "").encode("ascii", "ignore")
                                    .decode("ascii").lower()) if p]
    while palavras and _norm(palavras[-1]) in SUFIXOS:
        palavras.pop()
    return _norm(" ".join(palavras))


def bloqueado(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(b in host for b in BLOQUEADOS)


def brave(key: str, client: httpx.Client | None = None) -> Search:
    http = client or httpx.Client(timeout=20)

    def run(q: str) -> list[dict]:
        r = http.get(BRAVE, params={"q": q, "count": 8, "country": "BR"},
                     headers={"Accept": "application/json", "X-Subscription-Token": key})
        r.raise_for_status()
        return [{"titulo": i.get("title", ""), "url": i.get("url", ""), "resumo": i.get("description", "")}
                for i in r.json().get("web", {}).get("results", [])[:8]]
    return run


@dataclass
class Lead:
    razao_social: str
    nome_fantasia: str | None
    municipio: str | None
    uf: str | None
    decisor: str | None


def _menciona(r: dict, alvos: list[str]) -> bool:
    texto = _norm(r["url"] + " " + r["titulo"] + " " + r["resumo"])
    return any(a and len(a) >= 4 and a[:12] in texto for a in alvos)


def _telefones(texto: str) -> list[str]:
    out = []
    for m in TEL.finditer(texto):
        v = validar("".join(m.groups()))
        if v["status"] == "valido" and v["e164"] not in out:
            out.append(v["e164"])
    return out


def investigar(lead: Lead, search: Search, max_funcionarios: int | None = None, buscar_decisor: bool = True,
               juiz: Callable[[str, str], str] | None = None) -> dict:
    """Até 4 buscas por lead (mesmo orçamento do script gratuito). Devolve o enriquecimento com fontes."""
    alvos = [nome_base(lead.nome_fantasia or ""), nome_base(lead.razao_social)]
    nome = lead.nome_fantasia or lead.razao_social
    lugar = " ".join(x for x in (lead.municipio, lead.uf) if x)
    buscas: list[dict] = []
    resultados: list[dict] = []

    def buscar(q: str) -> list[dict]:
        try:
            rs = search(q)
        except Exception as e:  # falha de busca não derruba o lote: registra e segue
            buscas.append({"q": q, "erro": type(e).__name__})
            return []
        buscas.append({"q": q, "n": len(rs)})
        resultados.extend(rs)
        return rs

    out: dict = {"site_oficial": None, "telefone_comercial": None, "whatsapp_publico": None, "linkedin_empresa": None,
                 "linkedin_decisor": None, "porte_linkedin": None, "porte_ate_limite": None, "fontes": {}}

    # 1) porte primeiro: se a faixa inteira passa do limite, não gasta mais buscas
    for r in buscar(f"{lead.razao_social} linkedin funcionarios employees"):
        if "linkedin.com/company/" in r["url"] and _menciona(r, alvos):
            out["linkedin_empresa"] = out["linkedin_empresa"] or r["url"]
            out["fontes"].setdefault("linkedin_empresa", r["url"])
            m = FUNC.search(r["resumo"])
            if m and not out["porte_linkedin"]:
                lo, hi = (int(re.sub(r"\D", "", g)) for g in m.groups())
                out["porte_linkedin"] = f"{lo}-{hi}"
                out["fontes"]["porte_linkedin"] = r["url"]
                if max_funcionarios:
                    out["porte_ate_limite"] = "sim" if hi <= max_funcionarios else ("nao" if lo > max_funcionarios else "provavel")
    if out["porte_ate_limite"] == "nao":
        out.update(buscas=buscas, confianca="media", motivo="porte acima do limite (LinkedIn)")
        return out

    # 2) site oficial: primeiro domínio próprio (não agregador) que menciona a empresa
    for r in buscar(f"{nome} {lugar} site oficial"):
        if not bloqueado(r["url"]) and _menciona(r, alvos):
            u = urlparse(r["url"])
            out["site_oficial"] = f"{u.scheme}://{u.hostname}"
            out["fontes"]["site_oficial"] = r["url"]
            break

    # 3) contato comercial público: telefone e WhatsApp em resultados que mencionam a empresa
    for r in buscar(f"{nome} {lugar} telefone whatsapp contato"):
        if bloqueado(r["url"]) or not _menciona(r, alvos):
            continue
        texto = f"{r['titulo']} {r['resumo']} {r['url']}"
        if not out["whatsapp_publico"] and (w := WA.search(texto)):
            v = validar(w.group(1))
            if v["status"] == "valido":
                out["whatsapp_publico"], out["fontes"]["whatsapp_publico"] = v["e164"], r["url"]
        if not out["telefone_comercial"] and (tels := _telefones(texto)):
            out["telefone_comercial"], out["fontes"]["telefone_comercial"] = tels[0], r["url"]

    # 4) LinkedIn do decisor (perfil profissional público; nada de telefone pessoal)
    if buscar_decisor and lead.decisor:
        primeiro_ultimo = [p for p in _norm_words(lead.decisor) if len(p) > 2]
        for r in buscar(f"\"{lead.decisor}\" {nome} linkedin"):
            if "linkedin.com/in/" in r["url"] and primeiro_ultimo and \
                    all(p in _norm(r["titulo"] + r["url"]) for p in (primeiro_ultimo[0], primeiro_ultimo[-1])):
                out["linkedin_decisor"], out["fontes"]["linkedin_decisor"] = r["url"], r["url"]
                break

    # 5) juiz opcional: a IA pode trocar o site escolhido, mas só por uma URL que veio das buscas
    if juiz and resultados:
        try:
            escolha = json.loads(juiz(_PROMPT_JUIZ, json.dumps({"empresa": nome, "cidade": lugar, "resultados": [
                {"url": r["url"], "titulo": r["titulo"][:120]} for r in resultados if not bloqueado(r["url"])][:20]},
                ensure_ascii=False)))
            urls = {r["url"] for r in resultados}
            site = escolha.get("site_oficial")
            if site in urls and not bloqueado(site):
                u = urlparse(site)
                out["site_oficial"], out["fontes"]["site_oficial"] = f"{u.scheme}://{u.hostname}", site
            elif site == "":
                out["site_oficial"] = None
                out["fontes"].pop("site_oficial", None)
            out["juiz"] = "ok"
        except Exception as e:
            out["juiz"] = f"falhou ({type(e).__name__}); mantida a heurística"

    achados = sum(1 for k in ("site_oficial", "telefone_comercial", "whatsapp_publico", "linkedin_decisor") if out[k])
    out.update(buscas=buscas, confianca="alta" if achados >= 3 else ("media" if achados else "baixa"))
    return out


def _norm_words(t: str) -> list[str]:
    return [_norm(p) for p in (t or "").split()]


_PROMPT_JUIZ = ("Você verifica o site oficial de uma empresa brasileira. Responda SÓ um JSON {\"site_oficial\": \"<url>\"} "
                "usando exatamente uma URL da lista recebida que seja o site da própria empresa, ou \"\" se nenhuma for. "
                "Nunca invente URL; agregadores de CNPJ, redes sociais e notícias não são site oficial.")
