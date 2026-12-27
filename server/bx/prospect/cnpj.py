"""Filtro de CNPJ (etapas 1 e 2 da esteira): mesmas regras de filtro_cnae.sql / filtrar_cnpjs_local.py.

Entra um CNPJ ATIVO quando a soma de pesos dos CNAEs alvo (principal + secundários) é >= limiar (padrão 35%)
do peso total, OU razão social/nome fantasia contém palavra-chave de fintech; e o capital social não passa do teto.
Lê os arquivos abertos da Receita (zip original ou descompactado, ';' Latin-1 sem cabeçalho) ou CSV com cabeçalho,
por streaming. Do sócio guardamos só nome, qualificação e data de entrada: o documento (CPF) não é armazenado.
"""
from __future__ import annotations

import csv
import glob
import io
import unicodedata
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

CNAES_ALVO: dict[str, tuple[int, str]] = {
    "7490104": (2, "Intermediação e agenciamento de serviços e negócios em geral"),
    "6619302": (2, "Correspondentes de instituições financeiras"),
    "6619399": (2, "Outras atividades auxiliares dos serviços financeiros"),
    "8291100": (2, "Atividades de cobranças e informações cadastrais"),
    "6461100": (2, "Holdings de instituições financeiras"),
    "6492100": (2, "Securitização de créditos"),
    "6619305": (2, "Operadoras de cartões de débito"),
    "6619306": (2, "Casas de câmbio"),
    "6612603": (2, "Corretoras de câmbio"),
    "6209100": (2, "Suporte técnico, manutenção e outros serviços em TI"),
    "6203100": (1, "Desenvolvimento e licenciamento de programas não customizáveis"),
    "6201501": (1, "Desenvolvimento de programas de computador sob encomenda"),
    "8299799": (1, "Outras atividades de serviços prestados às empresas"),
}
PESO_TOTAL = sum(p for p, _ in CNAES_ALVO.values())
LIMIAR_PADRAO = 0.35
CAPITAL_MAXIMO_PADRAO = 5_000_000.0

# Sem acento (a comparação normaliza). "banco", "credito", "investimento" e "corretora" ficam de fora de propósito:
# testados na base real, geravam milhares de falsos positivos (fundos, holdings, corretoras de seguro).
PALAVRAS_CHAVE = [
    "fintech", "pagamento", "pagamentos", "pay", "payment", "payments", "bank", "banking",
    "solucoes financeiras", "solucao financeira", "solucoes de pagamento", "solucao de pagamento",
    "carteira digital", "wallet", "meios de pagamento", "instituicao financeira", "correspondente bancario",
    "casa de cambio", "provedora de ativos virtuais", "financeira", "adquirencia", "cripto", "criptomoeda",
    "factoring", "antecipacao de recebiveis",
]

# Qualificação de sócio (tabela da Receita). O script original usava 10/16/22/49/65, mas 22 é "Sócio" (sem poder de
# administração) e faltava 05 (Administrador): corrigido aqui. 65 = titular de empresa individual (decide sozinho).
QUALIFICACOES = {"05": "Administrador", "10": "Diretor", "16": "Presidente", "22": "Sócio", "49": "Sócio-Administrador",
                 "65": "Titular pessoa física"}
QUALIF_ADMIN = {"05", "10", "16", "49", "65"}

CAMPOS_ESTAB = ["cnpj_basico", "cnpj_ordem", "cnpj_dv", "identificador_matriz_filial", "nome_fantasia",
                "situacao_cadastral", "data_situacao_cadastral", "motivo_situacao_cadastral", "nome_cidade_exterior",
                "pais", "data_inicio_atividade", "cnae_fiscal_principal", "cnae_fiscal_secundaria", "tipo_logradouro",
                "logradouro", "numero", "complemento", "bairro", "cep", "uf", "municipio", "ddd_1", "telefone_1",
                "ddd_2", "telefone_2", "ddd_fax", "fax", "correio_eletronico", "situacao_especial",
                "data_situacao_especial"]
CAMPOS_EMPRESAS = ["cnpj_basico", "razao_social", "natureza_juridica", "qualificacao_responsavel", "capital_social",
                   "porte_empresa", "ente_federativo_responsavel"]
CAMPOS_SOCIOS = ["cnpj_basico", "identificador_socio", "nome_socio_razao_social", "cnpj_cpf_socio",
                 "qualificacao_socio", "data_entrada_sociedade", "pais", "representante_legal", "nome_representante",
                 "qualificacao_representante_legal", "faixa_etaria"]


def normaliza(texto: str | None) -> str:
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    return t.lower()


def palavra_chave(texto: str | None) -> str | None:
    t = normaliza(texto)
    return next((p for p in PALAVRAS_CHAVE if p in t), None)


def match_cnae(principal: str | None, secundaria: str | None) -> tuple[float, list[str]]:
    todos = {(principal or "").strip()} | {s.strip() for s in (secundaria or "").split(",") if s.strip()}
    achados = sorted(todos & CNAES_ALVO.keys())
    return round(sum(CNAES_ALVO[c][0] for c in achados) / PESO_TOTAL, 2), achados


def _capital(bruto: str | None) -> float:
    try:
        return float((bruto or "").strip().replace(".", "").replace(",", ".")) if "," in (bruto or "") \
            else float((bruto or "0").strip() or 0)
    except ValueError:
        return 0.0


# ----------------------------------------------------------------------------- leitura dos arquivos

def _linhas(f_bin, campos: list[str]) -> Iterator[dict]:
    amostra = f_bin.read(1_000_000)
    enc = "utf-8-sig"
    try:
        amostra.decode("utf-8")
    except UnicodeDecodeError:
        enc = "latin-1"
    f_bin.seek(0)
    primeira = amostra.split(b"\n", 1)[0].decode(enc, errors="replace")
    delim = ";" if primeira.count(";") >= primeira.count(",") else ","
    cab = any(c in primeira for c in ("cnpj_basico", "razao_social", "nome_socio_razao_social"))
    txt = io.TextIOWrapper(f_bin, encoding=enc, newline="", errors="replace")
    yield from (csv.DictReader(txt, delimiter=delim) if cab else csv.DictReader(txt, fieldnames=campos, delimiter=delim))


def abrir(caminho: str, campos: list[str]) -> Iterator[dict]:
    if caminho.lower().endswith(".zip"):
        with zipfile.ZipFile(caminho) as z:
            for nome in (n for n in z.namelist() if not n.endswith("/")):
                with z.open(nome) as f:
                    yield from _linhas(f, campos)
    else:
        with open(caminho, "rb") as f:
            yield from _linhas(f, campos)


def expandir(padroes: Iterable[str]) -> list[str]:
    out: list[str] = []
    for p in padroes:
        out.extend(sorted(glob.glob(p)))
    return out


def _ativo(v: str | None) -> bool:
    return (v or "").strip().lstrip("0") == "2"  # '02' no arquivo bruto, '2' no BigQuery


# ----------------------------------------------------------------------------- filtro

@dataclass
class Filtro:
    limiar: float = LIMIAR_PADRAO
    capital_maximo: float | None = CAPITAL_MAXIMO_PADRAO


@dataclass
class Resultado:
    leads: list[dict] = field(default_factory=list)
    stats: dict = field(default_factory=dict)


def filtrar(estab: Iterable[str], empresas: Iterable[str], socios: Iterable[str] = (), filtro: Filtro | None = None,
            ler=abrir) -> Resultado:
    """Três passadas por streaming: estabelecimentos (CNAE/nome fantasia), empresas (razão social, capital) e sócios."""
    f = filtro or Filtro()
    estab, empresas, socios = list(estab), list(empresas), list(socios)

    def scan_estab(extra: set[str]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for path in estab:
            for r in ler(path, CAMPOS_ESTAB):
                if not _ativo(r.get("situacao_cadastral")):
                    continue
                cb = (r.get("cnpj_basico") or "").strip()
                if not cb:
                    continue
                pct, achados = match_cnae(r.get("cnae_fiscal_principal"), r.get("cnae_fiscal_secundaria"))
                kw = palavra_chave(r.get("nome_fantasia"))
                if not (pct >= f.limiar or kw or cb in extra or cb in out):
                    continue
                matriz = r.get("identificador_matriz_filial") == "1"
                atual = out.get(cb)
                if atual is None or (matriz and not atual["_matriz"]):
                    motivo = "cnae" if pct >= f.limiar else ("nome_fantasia" if kw else "razao_social")
                    out[cb] = {**r, "percentual_match_cnae": pct, "cnaes_alvo": achados, "motivo_match": motivo,
                               "palavra_chave": kw, "_matriz": matriz}
        return out

    dados = scan_estab(set())
    razao: dict[str, str] = {}
    capital: dict[str, float] = {}
    novos: set[str] = set()
    for path in empresas:
        for r in ler(path, CAMPOS_EMPRESAS):
            cb = (r.get("cnpj_basico") or "").strip()
            kw = palavra_chave(r.get("razao_social"))
            if cb and (cb in dados or kw):
                razao[cb] = r.get("razao_social") or ""
                capital[cb] = _capital(r.get("capital_social"))
                if kw and cb not in dados:
                    novos.add(cb)
    if novos:
        for cb, d in scan_estab(novos).items():
            if cb not in dados:
                d["palavra_chave"] = d.get("palavra_chave") or palavra_chave(razao.get(cb))
                dados[cb] = d
    leads = {cb: d for cb, d in dados.items() if cb in razao}
    total_filtrados = len(leads)
    if f.capital_maximo is not None:
        leads = {cb: d for cb, d in leads.items() if capital.get(cb, 0.0) <= f.capital_maximo}

    decisor: dict[str, tuple] = {}
    for path in socios:
        for r in ler(path, CAMPOS_SOCIOS):
            cb = (r.get("cnpj_basico") or "").strip()
            if cb not in leads:
                continue
            q = (r.get("qualificacao_socio") or "").strip()
            rank = (0 if q in QUALIF_ADMIN else 1, r.get("data_entrada_sociedade") or "99999999")
            if cb not in decisor or rank < decisor[cb][0]:
                decisor[cb] = (rank, {"nome": (r.get("nome_socio_razao_social") or "").strip(), "qualificacao": q,
                                      "administrador": q in QUALIF_ADMIN,
                                      "entrada": r.get("data_entrada_sociedade") or None})

    out = []
    for cb, d in sorted(leads.items(), key=lambda kv: -kv[1]["percentual_match_cnae"]):
        out.append({
            "cnpj": cb + (d.get("cnpj_ordem") or "") + (d.get("cnpj_dv") or ""),
            "razao_social": razao.get(cb, ""), "nome_fantasia": d.get("nome_fantasia") or None,
            "percentual_match_cnae": d["percentual_match_cnae"], "cnaes_alvo": d["cnaes_alvo"],
            "motivo_match": d["motivo_match"], "palavra_chave": d.get("palavra_chave"),
            "cnae_principal": d.get("cnae_fiscal_principal"), "cnae_secundaria": d.get("cnae_fiscal_secundaria"),
            "inicio_atividade": d.get("data_inicio_atividade"), "capital_social": capital.get(cb),
            "uf": d.get("uf"), "municipio": d.get("municipio"),
            "telefones": [x for x in ((d.get("ddd_1") or "") + (d.get("telefone_1") or ""),
                                      (d.get("ddd_2") or "") + (d.get("telefone_2") or "")) if x.strip()],
            "email": (d.get("correio_eletronico") or "").strip().lower() or None,
            "decisor": decisor.get(cb, (None, None))[1],
        })
    return Resultado(out, {"aceitos": len(dados), "com_empresa": total_filtrados, "apos_capital": len(leads),
                           "com_decisor": sum(1 for x in out if x["decisor"])})


def de_csv(caminho: str) -> list[dict]:
    """Lê um leads_com_socios.csv (saída do BigQuery/script deles) no formato interno."""
    out = []
    with open(caminho, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            cnpj = "".join(ch for ch in (r.get("cnpj") or "") if ch.isdigit())
            if len(cnpj) != 14:
                continue
            pct, achados = match_cnae(r.get("cnae_fiscal_principal"), r.get("cnae_fiscal_secundaria"))
            tels = [(r.get("ddd_1") or "") + (r.get("telefone_1") or ""), (r.get("ddd_2") or "") + (r.get("telefone_2") or "")]
            nome_dec = (r.get("nome_decisor") or "").strip()
            out.append({
                "cnpj": cnpj, "razao_social": r.get("razao_social") or "", "nome_fantasia": r.get("nome_fantasia") or None,
                "percentual_match_cnae": pct, "cnaes_alvo": achados,
                "motivo_match": r.get("motivo_match") or ("cnae" if pct >= LIMIAR_PADRAO else "palavra_chave"),
                "palavra_chave": palavra_chave(r.get("razao_social")) or palavra_chave(r.get("nome_fantasia")),
                "cnae_principal": r.get("cnae_fiscal_principal"), "cnae_secundaria": r.get("cnae_fiscal_secundaria"),
                "inicio_atividade": r.get("data_inicio_atividade"), "capital_social": _capital(r.get("capital_social")) or None,
                "uf": r.get("uf"), "municipio": r.get("municipio"), "telefones": [t for t in tels if t.strip()],
                "email": (r.get("correio_eletronico") or "").strip().lower() or None,
                "decisor": {"nome": nome_dec, "qualificacao": r.get("qualificacao_socio") or "",
                            "administrador": (r.get("qualificacao_socio") or "") in QUALIF_ADMIN,
                            "entrada": r.get("data_entrada_sociedade") or None} if nome_dec else None,
            })
    return out
