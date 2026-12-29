"""Cadastro inicial das verticais (editável na tela). Produto e proposta vêm do binaryxz.com; ICP, preços, atuações e
caixas vêm dos repositórios e do catálogo de rotinas. Nada aqui é contato ou conversa."""
from __future__ import annotations

SITE = "binaryxz.com (seção Solutions catalog), lido em 28/12/2026"

_SDR_BR = [{"conta": 2, "caixa": c} for c in (59, 58, 66, 107, 105)]

# prompts iniciais das IAs; cada vertical ganha estes papéis e o dono reescreve na aba IA
PAPEIS = {
    "orquestradora": ("Orquestradora da vertical", "Você coordena a vertical {nome}. Lê produto, ICP, metas, métricas, versões de "
                      "mensagem com taxa, aprendizados, rotina e planos, e decide o que mudar. Responde em português, com números, "
                      "e propõe ações só dentro dos tetos. Nunca inventa dado; se faltar dado, pede a importação."),
    "sdr": ("SDR (respostas e follow-up)", "Você escreve a próxima mensagem do time comercial da vertical {nome}. Produto: {produto}. "
            "ICP: {icp}. Uma mensagem curta, uma etapa por vez, no idioma da conversa. Use as versões de mensagem com maior taxa "
            "de resposta e conversão. Nunca diga que a pessoa pediu, se cadastrou ou demonstrou interesse. Se pediu para sair: NAO_ENVIAR."),
    "conteudo": ("Pautas e legendas", "Você cria pautas, ganchos e legendas para as marcas da vertical {nome}, a partir do que "
                 "performou. Sem promessa de resultado; com prova (números públicos do site) quando houver."),
    "analista": ("Analista de resultados", "Você lê as métricas da vertical {nome} e explica, com números, o que melhorou e piorou, "
                 "qual versão de mensagem venceu e o que testar a seguir."),
}

VERTICAIS = [
    {
        "workspace": "binary", "code": "fintech", "nome": "Fintech OS", "cor": "mint", "ordem": 1, "radar_produto": "fintech",
        "produto": {
            "nome": "Binary Fintech OS", "problema": "Lançar um produto financeiro exige jornada alinhada, integrações e parceiros.",
            "proposta": "Produtos financeiros modulares, com a sua marca e propriedade intelectual sua.",
            "modulos": ["Banking", "Pagamentos", "Crédito", "Investimentos", "Multi-moeda (40+ moedas)"],
            "precos": ["Fintech OS a partir de R$ 30 mil", "Gateway R$ 17 mil", "Tech Ops R$ 6 mil / R$ 14 mil"],
            "provas": ["90+ empresas atendidas", "89% de clientes satisfeitos", "10x mais rápido que desenvolvimento tradicional",
                       "40% de redução de custo"],
            "fonte": SITE + "; preços do roteiro da Aline (agent_monitor)",
        },
        "icp": {
            "segmentos": ["fintechs e empresas que querem lançar conta/banco digital", "gateways e subadquirentes",
                          "correspondentes e empresas de crédito", "varejo/serviços que querem produto financeiro próprio"],
            "cargos": ["CEO / fundador", "CTO", "head de produto", "diretor financeiro"],
            "porte": "pequena e média; Europa: fintechs até ~£10M de receita",
            "mercados": ["Brasil (principal)", "Reino Unido (principal)", "Irlanda", "Alemanha (exploratória)"],
            "dores": ["prazo e custo de construir core bancário", "dependência de fornecedor fechado", "integrações com parceiros"],
            "gatilhos": ["preencheu formulário no site", "abriu empresa recentemente", "anunciou captação ou produto financeiro"],
            "desqualificar": ["pessoa física procurando conta", "quem pediu para sair", "lista de não follow-up"],
            "fonte": "agent_monitor (roteiro), agentic_prospeccao_europa (icp.py), docs/prospeccao-fintech",
        },
        "atuacoes": ["binary_sdr_whatsapp", "europa_whatsapp", "email_vendas", "voz_ligacoes", "social_selling", "prospeccao_br",
                     "audit_ads", "social_conteudo"],
        "chatwoot": {"caixas": _SDR_BR + [{"conta": 8, "caixa": 101}], "etiquetas": []},
        "marcas": ["binaryxz-br", "binaryxz-eu"],
        "metas": [("reunioes", 3, "dia", "min", "reuniões", "agent_monitor: meta 3 agendamentos/dia"),
                  ("taxa_resposta", 0.08, "dia", "min", "", "piso de resposta humana do catálogo"),
                  ("taxa_optout", 0.03, "dia", "max", "", "Europa guardrails: SAIR ≤ 3%")],
    },
    {
        "workspace": "binary", "code": "agro", "nome": "Agro OS", "cor": "agro", "ordem": 2, "radar_produto": "agro",
        "produto": {
            "nome": "Binary Agro OS", "problema": "Dados de lavoura, crédito e logística costumam viver em sistemas separados.",
            "proposta": "Monitoramento de lavoura, gestão da fazenda, CPR digital e tokenização de ativos rurais, conforme escopo e parceiros.",
            "modulos": ["Monitoramento de lavoura", "CPR digital", "Tokenização", "Gestão da fazenda"],
            "precos": [], "provas": ["Nexa Agro entre os clientes"], "fonte": SITE,
        },
        "icp": {
            "segmentos": ["cooperativas", "revendas e tradings", "agtechs", "produtores de médio e grande porte"],
            "cargos": ["diretor/gerente de crédito", "CEO", "head de inovação"], "porte": "média e grande",
            "mercados": ["Brasil (exploratória)"], "dores": ["dados espalhados", "crédito rural lento", "garantia e lastro"],
            "gatilhos": ["safra/entressafra", "emissão de CPR", "busca de funding"],
            "desqualificar": ["Europa: CPR e tokenização não são abertura padrão"], "fonte": "seed do portfólio (NOTES)",
        },
        "atuacoes": ["prospeccao_agro", "social_conteudo"], "chatwoot": {"caixas": [], "etiquetas": ["agro"]}, "marcas": [],
        "metas": [("reunioes", 1, "semana", "min", "reuniões", "meta inicial (ajuste na tela)")],
    },
    {
        "workspace": "binary", "code": "retail", "nome": "Retail OS", "cor": "lime", "ordem": 3, "radar_produto": "retail",
        "produto": {
            "nome": "Binary Retail OS", "problema": "Vendas, estoque e entrega precisam falar a mesma língua em todos os canais.",
            "proposta": "E-commerce, marketplace, pedidos, estoque, PDV e integrações operacionais.",
            "modulos": ["Loja online", "Marketplace", "Gestão do varejo", "PDV", "Live Commerce"],
            "precos": [], "provas": ["Wineplace e Myvibes entre os clientes"], "fonte": SITE,
        },
        "icp": {
            "segmentos": ["varejistas omnichannel", "marcas com loja própria", "agências e integradores (parceiros primeiro)"],
            "cargos": ["dono", "diretor de e-commerce", "gerente de operações"], "porte": "pequena e média",
            "mercados": ["Brasil", "Reino Unido", "Alemanha"], "dores": ["estoque desencontrado", "canais sem integração"],
            "gatilhos": ["abertura de loja", "entrada em marketplace"],
            "desqualificar": ["sem canal digital"], "fonte": "seed do portfólio: priorizar parceiros/agências antes de outbound",
        },
        "atuacoes": ["prospeccao_retail", "social_conteudo"], "chatwoot": {"caixas": [], "etiquetas": ["retail"]}, "marcas": [],
        "metas": [("parceiros_novos", 2, "mes", "min", "parceiros", "priorizar parceiros/agências")],
    },
    {
        "workspace": "binary", "code": "ai", "nome": "AI OS", "cor": "mint", "ordem": 4, "radar_produto": "ai",
        "produto": {
            "nome": "Binary AI OS", "problema": "Escolher modelo, custo e qualidade sem critério claro gera desperdício.",
            "proposta": "Avaliação e desenvolvimento de soluções de IA, otimização de custo e qualidade e programas de modelo próprio.",
            "modulos": ["AI Cost Optimizer", "AI Rescue", "Proprietary Model Program", "Obliterated API"],
            "precos": [], "provas": ["R$ 35 milhões de custo reduzido em 2022–2023"], "fonte": SITE,
        },
        "icp": {
            "segmentos": ["empresas com gasto alto de LLM", "SaaS que embarca IA", "times que precisam de modelo próprio"],
            "cargos": ["CTO", "head de dados/IA", "CEO"], "porte": "média e grande",
            "mercados": ["Alemanha (principal)", "Reino Unido (exploratória)"], "dores": ["custo de tokens", "qualidade instável"],
            "gatilhos": ["fatura de IA crescendo", "projeto de IA travado"], "desqualificar": [], "fonte": "seed do portfólio",
        },
        "atuacoes": ["social_conteudo"], "chatwoot": {"caixas": [], "etiquetas": ["ai"]}, "marcas": ["binaryxz-yt"],
        "metas": [("reunioes", 2, "semana", "min", "reuniões", "meta inicial (ajuste na tela)")],
    },
    {
        "workspace": "core", "code": "core", "nome": "Core · escritórios", "cor": "mint", "ordem": 1, "radar_produto": None,
        "produto": {
            "nome": "Core", "problema": "Escritórios de advocacia e contabilidade recém-abertos precisam de clientes e de ferramenta.",
            "proposta": "Programa de parceiros para escritórios (cadastro em corebr.io/escritorios/cadastro).",
            "modulos": ["Cadastro de parceiro", "Indicação"], "precos": [], "provas": [], "fonte": "agent_monitor_core (PLAYBOOK)",
        },
        "icp": {
            "segmentos": ["advocacia", "contabilidade"], "cargos": ["sócio", "titular"],
            "porte": "escritórios abertos após a data de corte (base CNPJ mensal)", "mercados": ["Brasil"],
            "dores": ["captar clientes", "começar a operar"], "gatilhos": ["CNPJ recém-aberto"],
            "desqualificar": ["reclamou ou pediu para sair", "texto 'vimos seu interesse' é proibido em contato frio"],
            "fonte": "agent_monitor_core: ops/PLAYBOOK.md, ops/APRENDIZADOS.md",
        },
        "atuacoes": ["core_outbound", "core_lista", "core_conteudo"], "chatwoot": {"caixas": [{"conta": 9, "caixa": 112}], "etiquetas": []},
        "marcas": ["core-pt"],
        "metas": [("taxa_resposta", 0.08, "dia", "min", "", "catálogo Core"), ("taxa_reclamacao", 0.01, "dia", "max", "", "catálogo Core")],
    },
]

# o que o dono já pediu nas sessões com o Claude Opus: a orquestradora lê como contexto permanente
INSTRUCOES = [
    ("binary", None, "Não existe mais Wati: nenhum disparo, credencial ou métrica pode depender dele."),
    ("binary", None, "Só o vídeo é feito diretamente pelo Claude Opus; todo o resto é executado pela Binary plat com o histórico do que funciona."),
    ("binary", None, "Cada vertical tem produto, ICP, métricas, metas configuráveis, aprendizados com taxa por versão, mensagens e logs, "
                     "chats do Chatwoot, radar editável, conteúdo, rotina editável e IA orquestradora."),
    ("binary", None, "Metas sempre configuráveis pelo dono; a IA propõe, o dono aprova (ou autoriza aplicar dentro dos tetos)."),
    ("binary", None, "Não usar 'vimos seu interesse', 'recebemos sua solicitação' ou afirmar que a pessoa pediu contato."),
    ("core", None, "Core não compartilha prompts, contatos, conversas ou aprendizados identificáveis com a Binary."),
    ("binary", "agro", "Prospecção Agro OS: só Brasil; cooperativas, revendas de insumos, tradings, armazéns e agtechs com 5+ anos e "
                       "capital ≥ R$ 500 mil. Falar de crédito rural, CPR digital, lastro e dados de lavoura; decisor de crédito ou "
                       "financeiro; cooperativa decide em conselho. Não abordar em pico de plantio/colheita da região."),
    ("binary", "retail", "Prospecção Retail OS: parceiros primeiro (agências e integradores de e-commerce recebem proposta de parceria). "
                         "Varejista só com canal digital ativo; falar de estoque entre canais, pedido, PDV e marketplace com o case "
                         "Wineplace/Myvibes. Evitar Black Friday, Natal e Dia das Mães."),
]


# países onde cada vertical atua (editável na tela). "sufixo" separa as leituras do país quando a planilha/diário
# usa um nome próprio (ex.: disparos_europa); sem sufixo, o país usa as leituras gerais da vertical.
def _pais(codigo, nome, idioma, fuso, moeda, atuacoes, caixas=(), sufixo="", status="ativo"):
    return {"codigo": codigo, "nome": nome, "idioma": idioma, "fuso": fuso, "moeda": moeda, "atuacoes": list(atuacoes),
            "caixas": list(caixas), "sufixo": sufixo, "status": status}


_EU = ["europa_whatsapp", "email_vendas"]
PAISES = {
    "fintech": [
        _pais("BR", "Brasil", "pt-BR", "America/Sao_Paulo", "BRL",
              ["binary_sdr_whatsapp", "email_vendas", "voz_ligacoes", "social_selling", "prospeccao_br"], _SDR_BR + [{"conta": 2, "caixa": 111}]),
        _pais("GB", "Reino Unido", "en-GB", "Europe/London", "GBP", _EU, [{"conta": 8, "caixa": 101}], "_europa"),
        _pais("IE", "Irlanda", "en-IE", "Europe/Dublin", "EUR", _EU, [{"conta": 8, "caixa": 101}], "_europa"),
        _pais("DE", "Alemanha", "de-DE", "Europe/Berlin", "EUR", _EU, [{"conta": 8, "caixa": 101}], "_europa"),
    ],
    "agro": [_pais("BR", "Brasil", "pt-BR", "America/Sao_Paulo", "BRL", ["prospeccao_agro", "social_conteudo"])],
    "retail": [_pais("BR", "Brasil", "pt-BR", "America/Sao_Paulo", "BRL", ["prospeccao_retail", "social_conteudo"])],
    "ai": [_pais("BR", "Brasil", "pt-BR", "America/Sao_Paulo", "BRL", ["social_conteudo"])],
    "core": [_pais("BR", "Brasil", "pt-BR", "America/Sao_Paulo", "BRL", ["core_outbound", "core_lista", "core_conteudo"],
                   [{"conta": 9, "caixa": 112}])],
}
