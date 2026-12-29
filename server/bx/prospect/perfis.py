"""Perfis de prospecção por vertical: CNAEs com peso, palavras-chave, porte e regras de pontuação de cada setor.

O Fintech é o perfil original (Binaryxz/docs, prospeccao-fintech). Agro e Retail seguem a mesma esteira
(filtro CNAE → decisor → telefone → enriquecimento com fonte → aprovação do dono), com as regras do setor.
Os CNAEs são da tabela CNAE 2.3 (IBGE/Receita). Pesos: 3 = núcleo do ICP, 2 = forte, 1 = adjacente.
Nada aqui envia mensagem; a abordagem (nota_abordagem) vira contexto do SDR e da orquestradora da vertical.
"""
from __future__ import annotations

from bx.prospect import cnpj as C

PERFIS: dict[str, dict] = {
    "fintech": {
        "nome": "Fintech OS", "cnaes": C.CNAES_ALVO, "palavras": C.PALAVRAS_CHAVE, "limiar": C.LIMIAR_PADRAO,
        "capital_minimo": None, "capital_maximo": C.CAPITAL_MAXIMO_PADRAO, "max_funcionarios": 50, "anos": (2, 12),
        "excluir": [], "bonus": {}, "fonte": "Binaryxz/docs prospeccao-fintech",
        "nota_abordagem": "",
    },
    "agro": {
        "nome": "Agro OS",
        "cnaes": {
            # cooperativas, revendas e tradings: quem financia e compra a safra (dono do crédito rural e da CPR)
            "4623199": (3, "Comércio atacadista de matérias-primas agrícolas não especificadas"),
            "4623108": (2, "Comércio atacadista de matérias-primas agrícolas com atividade de fracionamento"),
            "4632001": (3, "Comércio atacadista de cereais e leguminosas beneficiados"),
            "4622200": (3, "Comércio atacadista de soja"),
            "4621400": (2, "Comércio atacadista de café em grão"),
            "4623103": (2, "Comércio atacadista de algodão"),
            "4683400": (3, "Comércio atacadista de defensivos agrícolas, adubos, fertilizantes e corretivos do solo"),
            "4661300": (2, "Comércio atacadista de máquinas, aparelhos e equipamentos para uso agropecuário"),
            "4692300": (2, "Comércio atacadista de mercadorias em geral, com predominância de insumos agropecuários"),
            "5211701": (2, "Armazéns gerais - emissão de warrant"),
            "5211799": (1, "Depósitos de mercadorias para terceiros (armazenagem de grãos)"),
            "1061901": (1, "Beneficiamento de arroz"),
            "0161003": (2, "Serviço de preparação de terreno, cultivo e colheita"),
            "0161099": (1, "Atividades de apoio à agricultura não especificadas"),
            "6470101": (1, "Fundos de investimento (FIAGRO)"),
            "6492100": (1, "Securitização de créditos (CRA/CPR)"),
            # agtechs (software para o campo)
            "6201501": (1, "Desenvolvimento de programas de computador sob encomenda"),
            "6203100": (1, "Desenvolvimento e licenciamento de programas não customizáveis"),
        },
        "palavras": ["cooperativa agro", "coop agro", "agropecuaria", "agricola", "agronegocio", "agro ", "agrotech",
                     "agtech", "graos", "cereais", "insumos agricolas", "sementes", "fertilizantes", "defensivos",
                     "armazens gerais", "cerealista", "trading agricola", "fiagro", "cpr ", "pecuaria"],
        "limiar": 0.12, "capital_minimo": 500_000.0, "capital_maximo": None, "max_funcionarios": 2000, "anos": (5, 60),
        "excluir": ["mei", "comercio varejista de animais", "pet shop", "floricultura"],
        "bonus": {"cooperativa": 12, "armazens gerais": 6, "fiagro": 8, "cerealista": 6},
        "fonte": "ICP Agro OS (cooperativas, revendas, tradings, agtechs; média e grande)",
        "nota_abordagem": (
            "Agro: falar de crédito rural, CPR digital, lastro e garantia, e dados de lavoura; nunca de 'banco'. "
            "Decisor típico: diretor/gerente de crédito, financeiro ou presidente da cooperativa. "
            "Respeitar o calendário: evitar abordagem na semana de pico de plantio e colheita da região; "
            "melhor janela é entressafra e período de renegociação/funding. Contato em horário comercial de MT/GO/PR/RS. "
            "Cooperativa decide em conselho: pedir reunião com o gerente e material para levar ao conselho. "
            "Europa: CPR e tokenização não são abertura padrão (não prospectar fora do Brasil)."),
    },
    "retail": {
        "nome": "Retail OS",
        "cnaes": {
            # varejo com operação digital ou multi-loja
            "4713004": (3, "Lojas de departamentos ou magazines"),
            "4781400": (3, "Comércio varejista de artigos do vestuário e acessórios"),
            "4782201": (2, "Comércio varejista de calçados"),
            "4772500": (2, "Comércio varejista de cosméticos, produtos de perfumaria e de higiene pessoal"),
            "4754701": (2, "Comércio varejista de móveis"),
            "4753900": (2, "Comércio varejista de eletrodomésticos e equipamentos de áudio e vídeo"),
            "4751201": (2, "Comércio varejista de equipamentos e suprimentos de informática"),
            "4723700": (2, "Comércio varejista de bebidas"),
            "4789099": (1, "Comércio varejista de outros produtos não especificados"),
            "4763601": (1, "Comércio varejista de brinquedos e artigos recreativos"),
            "4774100": (1, "Comércio varejista de artigos de óptica"),
            "4755502": (1, "Comércio varejista de artigos de armarinho"),
            # vendas online e marketplace
            "4713002": (2, "Lojas de variedades, exceto lojas de departamentos ou magazines"),
            "7319004": (1, "Consultoria em publicidade (agências: canal de parceiros)"),
            "7319002": (1, "Promoção de vendas"),
            # integradores e agências de e-commerce: parceiros primeiro
            "6201501": (2, "Desenvolvimento de programas sob encomenda (integradores de e-commerce)"),
            "6204000": (2, "Consultoria em tecnologia da informação"),
            "7311400": (1, "Agências de publicidade"),
        },
        "palavras": ["store", "shop", "loja", "lojas", "e-commerce", "ecommerce", "marketplace", "varejo", "magazine",
                     "outlet", "moda", "commerce", "omnichannel", "integrador", "vtex", "shopify", "nuvemshop"],
        "limiar": 0.10, "capital_minimo": 50_000.0, "capital_maximo": 20_000_000.0, "max_funcionarios": 500, "anos": (2, 25),
        "excluir": ["mei"],
        "bonus": {"e-commerce": 8, "ecommerce": 8, "marketplace": 8, "integrador": 10, "omnichannel": 6, "vtex": 6,
                  "shopify": 6, "nuvemshop": 6},
        "fonte": "ICP Retail OS (omnichannel, marca própria, agências e integradores como parceiros)",
        "nota_abordagem": (
            "Retail: parceiros primeiro. Agências e integradores de e-commerce recebem proposta de parceria (revenda/indicação), "
            "não de venda direta. Varejista: falar de estoque desencontrado entre canais, pedido, PDV e marketplace, com o case "
            "Wineplace/Myvibes. Exigir canal digital ativo (site ou marketplace); sem canal digital, descartar. "
            "Evitar abordagem em datas de pico de venda (Black Friday, Natal, Dia das Mães): melhor janela é o mês seguinte. "
            "Decisor: dono, diretor de e-commerce ou gerente de operações."),
    },
}
PADRAO = "fintech"


def perfil(vertical: str | None) -> dict:
    return PERFIS.get(vertical or PADRAO) or PERFIS[PADRAO]


def peso_total(p: dict) -> int:
    return sum(w for w, _ in p["cnaes"].values()) or 1


def match_cnae(p: dict, principal: str | None, secundaria: str | None) -> tuple[float, list[str]]:
    if p is PERFIS["fintech"]:
        return C.match_cnae(principal, secundaria)        # regra original, sem mudança
    todos = {c.strip() for c in ([principal or ""] + (secundaria or "").split(",")) if c.strip()}
    achados = sorted(todos & p["cnaes"].keys())
    # o principal pesa em dobro: é o que a empresa faz de fato
    soma = sum(p["cnaes"][c][0] * (2 if c == (principal or "").strip() else 1) for c in achados)
    return round(min(soma / peso_total(p), 1.0), 2), achados


def palavra_chave(p: dict, *textos: str | None) -> str | None:
    for t in textos:
        n = f" {C.normaliza(t)} "
        for k in p["palavras"]:
            if C.normaliza(k).strip() and f"{C.normaliza(k).strip()}" in n:
                return k.strip()
    return None


def excluido(p: dict, *textos: str | None) -> str | None:
    for t in textos:
        n = f" {C.normaliza(t)} "
        for k in p["excluir"]:
            if f" {C.normaliza(k)} " in n:
                return k
    return None
