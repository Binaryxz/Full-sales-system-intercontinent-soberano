"""Base inicial do radar, organizada pelos produtos da Binary.

- Planilhas enviadas pelo time (Fintech OS BR/Europa, Tech Operations) e a lista do chat entram como
  `tracked`: são monitorados desde já. `data/planilhas.json` é gerado a partir das planilhas.
- Concorrentes levantados na pesquisa de 27/12/2026 (Agro, AI, Retail OS e benchmark do sistema comercial)
  entram como `suggested`: o time confirma antes de a coleta começar.

Níveis: 0 não tem · 1 básico/parcial · 2 completo · 3 referência de mercado.
`our_level` é honesto: None (não avaliado) até alguém registrar evidência; nada de autoavaliação no chute.
Os níveis dos concorrentes vêm de material público (muitas vezes do próprio fornecedor) e precisam
de revisão humana — por isso cada um tem evidência e URL.
"""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session as Db

from bx.db.models import Capability, Competitor, CompetitorCapability, CompetitorSource, Workspace

PRODUCTS = {
    "fintech": "Binary Fintech OS", "tech_ops": "Binary Tech Operations", "agro": "Binary Agro OS",
    "ai": "Binary AI OS", "retail": "Binary Retail OS", "sales_platform": "Sistema comercial (esta plataforma)",
}
N = None  # não avaliado: o time preenche com evidência (PUT /radar/capabilities/{key})
AIOS = "OpenAPI pública de binaryplat.app.runonflux.io em 27/12/2026"

# produto, key, área, rótulo, peso (1-3), nosso nível, evidência
PRODUCT_CAPABILITIES = [
    ("fintech", "fin_account", "Core bancário", "Conta PF/PJ white label", 3, N, None),
    ("fintech", "fin_pix", "Core bancário", "Pix, boleto, TED e pagamento de contas", 3, N, None),
    ("fintech", "fin_cards", "Core bancário", "Emissão de cartões", 2, N, None),
    ("fintech", "fin_acquiring", "Core bancário", "Adquirência / maquininha", 2, N, None),
    ("fintech", "fin_credit", "Core bancário", "Crédito como serviço (CaaS)", 2, N, None),
    ("fintech", "fin_escrow", "Core bancário", "Conta escrow", 1, N, None),
    ("fintech", "fin_kyc", "Compliance", "Onboarding/KYC/PLD integrados", 3, N, None),
    ("fintech", "fin_license", "Compliance", "Licença própria (IP/SCD) ou parceiro regulado", 3, N, None),
    ("fintech", "fin_app", "Produto", "App e internet banking white label prontos", 3, N, None),
    ("fintech", "fin_api", "Produto", "API/SDK pública documentada", 2, N, None),
    ("fintech", "fin_eu", "Europa", "Contas IBAN / e-money no Reino Unido e UE", 2, N, None),
    ("fintech", "fin_price", "Comercial", "Setup e mensalidade competitivos / preço público", 2, N, None),
    ("tech_ops", "tops_fintech", "Entrega", "Projetos fintech/regulados entregues", 3, N, None),
    ("tech_ops", "tops_ai", "Entrega", "Projetos com IA em produção", 2, N, None),
    ("tech_ops", "tops_nearshore", "Time", "Time nearshore na UE (Portugal) / fuso UK", 2, N, None),
    ("tech_ops", "tops_cases", "Comercial", "Portfólio e cases públicos", 2, N, None),
    ("tech_ops", "tops_design", "Entrega", "Design de produto / UX", 1, N, None),
    ("agro", "agro_cpr", "Crédito", "Emissão e registro de CPR digital (B3/CERC)", 3, N, None),
    ("agro", "agro_token", "Crédito", "Tokenização de CPR / grãos", 2, N, None),
    ("agro", "agro_risk", "Crédito", "Análise de risco de crédito agro (dados, satélite)", 3, N, None),
    ("agro", "agro_funding", "Crédito", "Funding no mercado de capitais (Fiagro, CRA)", 2, N, None),
    ("agro", "agro_account", "Banco", "Conta digital do produtor", 2, N, None),
    ("agro", "agro_barter", "Comercial", "Barter grãos × insumos", 2, N, None),
    ("agro", "agro_coop", "Comercial", "Solução para cooperativas, revendas e tradings", 3, N, None),
    ("ai", "ai_onprem", "Implantação", "On-premise / air-gapped", 3, N, None),
    ("ai", "ai_eu", "Implantação", "Residência de dados na UE garantida", 3, N, None),
    ("ai", "ai_multimodel", "Modelos", "Vários modelos no mesmo produto", 2, 2, f"/v1/models com vários modelos — {AIOS}"),
    ("ai", "ai_agents", "Agentes", "Agentes e automações", 3, 1, f"/v1/agente existe; sem construtor visual nem orquestração — {AIOS}"),
    ("ai", "ai_rag", "Conhecimento", "Base de conhecimento (RAG)", 3, 2, f"/v1/rag/collections e /v1/rag/search — {AIOS}"),
    ("ai", "ai_finetune", "Modelos", "Fine-tuning / modelos próprios", 2, 1, "Polímata (forja) conectado; treino governado ainda não"),
    ("ai", "ai_connectors", "Integrações", "Conectores corporativos (Drive, SharePoint, CRM…)", 3, 1,
     f"/account/connectors existe; catálogo a confirmar — {AIOS}"),
    ("ai", "ai_governance", "Governança", "Governança, auditoria e EU AI Act", 3, 1, f"Políticas por chave (/v1 policies); sem trilha AI Act — {AIOS}"),
    ("ai", "ai_price", "Comercial", "Preço público e self-service", 2, 3, f"/public/plans e preço por Mtok públicos — {AIOS}"),
    ("retail", "ret_pos", "Loja", "PDV", 3, N, None),
    ("retail", "ret_erp", "Gestão", "ERP / estoque", 3, N, None),
    ("retail", "ret_fiscal", "Gestão", "Fiscal Brasil (NFC-e, SAT)", 2, N, None),
    ("retail", "ret_omni", "Vendas", "E-commerce / omnichannel unificado", 3, N, None),
    ("retail", "ret_payments", "Financeiro", "Pagamentos integrados", 3, N, None),
    ("retail", "ret_loyalty", "Vendas", "Fidelidade / CRM do varejo", 2, N, None),
    ("retail", "ret_banking", "Financeiro", "Conta, crédito e antecipação para o lojista", 2, N, None),
    ("retail", "ret_eu", "Mercado", "Operação no Reino Unido / Alemanha", 2, N, None),
]

# Benchmark do sistema comercial (esta plataforma). Nível nosso conhecido: é o que roda na v0.1.
# key, área, rótulo, peso, nosso nível, evidência
CAPABILITIES = [
    ("send_email", "Execução", "Envio real de e-mail em sequência (com outbox)", 3, 0,
     "Sem envio real na v0.1: outbox e portão de política entram na fase 2."),
    ("deliverability", "Execução", "Entregabilidade: aquecimento, rotação de caixas e domínios", 3, 0,
     "Não existe na plataforma unificada."),
    ("whatsapp", "Execução", "WhatsApp em produção (envio + inbox)", 3, 1,
     "Só ingestão de conversas Chatwoot/Wati; sem envio."),
    ("linkedin", "Execução", "Automação de LinkedIn", 2, 0, "Não existe."),
    ("voice", "Execução", "Ligações / agente de voz", 2, 0, "Não existe; ligações só como fonte de treino planejada."),
    ("contact_data", "Dados", "Base própria de contatos B2B e enriquecimento", 3, 0,
     "Não temos base própria nem enriquecimento integrado."),
    ("gdpr_eu", "Dados", "Conformidade LGPD/GDPR operacional (DNC, consentimento, supressão)", 3, 1,
     "Modelo de consentimento/supressão e portão desenhados; listas DNC e operação ainda não."),
    ("ai_sdr", "IA", "SDR autônomo (pesquisa, escreve, envia, responde)", 3, 1,
     "Plays e rotinas portados; sem execução autônoma com envio."),
    ("ai_custom_models", "IA", "Modelos próprios por vertical / treino local", 2, 1,
     "Fábrica de IA (Polímata) conectada em leitura; treino governado ainda não."),
    ("experiments", "IA", "Experimentos com alocação estatística (bandit) e guardrails", 2, 3,
     "Thompson sampling com guardrails pré-registrados e falha fechada — acima do padrão de mercado."),
    ("governance", "Plataforma", "Governança: kill switch, níveis de risco, auditoria imutável", 2, 3,
     "Kill switches, R0–R4, auditoria append-only, modos off→on."),
    ("crm_pipeline", "CRM", "Pipeline de negócios / CRM", 3, 1, "Contas e visão 360 básicas; sem funil de negócios."),
    ("meetings", "CRM", "Agendamento de reuniões e calendário", 2, 0, "Não existe."),
    ("conv_intel", "CRM", "Inteligência de conversas (gravação, transcrição, coaching)", 1, 0, "Não existe."),
    ("integrations", "Plataforma", "Ecossistema de integrações (CRM, marketplace, API pública)", 2, 1,
     "Chatwoot, Wati e Polímata; sem marketplace nem API pública documentada."),
    ("social_publishing", "Social", "Agendamento e publicação em redes sociais", 2, 0,
     "Ainda não: o módulo de redes sociais virá do repositório que o usuário vai mandar."),
    ("social_listening", "Social", "Social listening / inbox de comentários", 1, 0, "Não existe."),
    ("i18n_markets", "Plataforma", "Operação multi-mercado (BR + EU, pt/en/de)", 2, 2, "Interface pt-BR, en-GB e de-DE; mercados por frente."),
    ("self_serve", "Go-to-market", "Onboarding self-service, plano grátis e preço público", 2, 0,
     "Sem onboarding self-service, sem preço público."),
    ("mobile", "Plataforma", "App móvel", 1, 1, "Painel responsivo; sem app nativo."),
]

E = "evidência pública — revisar"
COMPETITORS = [
    # name, site, categoria, mercados, preço, {capability: (nível, evidência, url)}, fontes extras
    ("11x", "https://www.11x.ai", "ai_sdr", ["global"], "Growth ~US$3.750/mês anual (estimativa de terceiros)",
     {"ai_sdr": (3, "Alice/Julian: SDR autônomo multicanal", "https://moderninbound.com/blog/artisan-vs-11x"),
      "contact_data": (3, "Base 400M+ contatos", "https://moderninbound.com/blog/artisan-vs-11x"),
      "send_email": (2, E, None), "whatsapp": (2, "Canais incluem WhatsApp e SMS", None), "voice": (2, "Julian: telefone", None),
      "linkedin": (2, E, None)}, ["https://www.11x.ai/pricing"]),
    ("Artisan", "https://www.artisan.co", "ai_sdr", ["global"], "Grátis (300 créditos) · US$250 · US$600/mês anual",
     {"ai_sdr": (3, "Ava: SDR autônomo", "https://instantly.ai/blog/artisan-vs-other-ai-sdr-tools/"),
      "contact_data": (3, "Base 250M+", "https://instantly.ai/blog/artisan-vs-other-ai-sdr-tools/"),
      "deliverability": (2, "Aquecimento e rotação de caixas", None), "send_email": (3, E, None),
      "linkedin": (2, E, None), "self_serve": (2, "Plano grátis", None)}, ["https://www.artisan.co/pricing"]),
    ("Salesforce Agentforce", "https://www.salesforce.com/agentforce/", "ai_sdr", ["global"],
     "Flex Credits US$500/100k (ação ≈ US$0,10); add-on Sales US$150/usuário",
     {"ai_sdr": (2, "Agentforce SDR", "https://dfyautomation.io/blog/ai-sdr-pricing/"), "crm_pipeline": (3, "Salesforce CRM", None),
      "integrations": (3, "AppExchange", None), "ai_custom_models": (2, "Agent builder", None), "governance": (2, "Trust Layer", None),
      "meetings": (2, E, None), "mobile": (2, E, None)}, ["https://www.salesforce.com/agentforce/pricing/"]),
    ("HubSpot Sales Hub + Breeze", "https://www.hubspot.com", "suite", ["global"],
     "Prospecting Agent US$1 por lead recomendado (desde abr/2026, Pro/Enterprise)",
     {"crm_pipeline": (3, "CRM nativo", None), "ai_sdr": (2, "Breeze Prospecting Agent", "https://marketbetter.ai/blog/best-outbound-sales-tools-2026/"),
      "send_email": (3, "Sequências", None), "meetings": (3, "Meetings", None), "integrations": (3, "Marketplace", None),
      "self_serve": (3, "Plano grátis", None), "social_publishing": (2, "Marketing Hub social", None), "mobile": (2, E, None),
      "contact_data": (2, "Base Apollo embutida no Breeze (segundo terceiros)", None)}, ["https://www.hubspot.com/pricing/sales"]),
    ("Outreach", "https://www.outreach.io", "engagement", ["global"], "Sob consulta (~US$100–200/usuário)",
     {"send_email": (3, "Sequências", None), "deliverability": (2, E, None), "conv_intel": (2, "Kaia", None),
      "ai_sdr": (2, "Agent Studio + MCP Server (2026)", "https://marketbetter.ai/blog/best-outbound-sales-tools-2026/"),
      "crm_pipeline": (2, "Deals/forecast", None), "meetings": (2, E, None), "integrations": (3, E, None)}, ["https://www.outreach.io/pricing"]),
    ("Salesloft (+Clari)", "https://www.salesloft.com", "engagement", ["global"], "Essentials ~US$125/usuário (estimativa)",
     {"send_email": (3, "Cadências", None), "conv_intel": (2, E, None), "crm_pipeline": (2, "Forecast com Clari", None),
      "meetings": (2, E, None), "integrations": (3, E, None), "ai_sdr": (1, E, None)}, ["https://www.salesloft.com/pricing"]),
    ("Apollo.io", "https://www.apollo.io", "engagement", ["global"], "Grátis · Basic ~US$49 · Pro ~US$79/usuário anual",
     {"contact_data": (3, "Base 230M+", None), "send_email": (3, E, None), "deliverability": (1, E, None),
      "ai_sdr": (2, E, None), "self_serve": (3, "Plano grátis", None), "linkedin": (1, E, None), "meetings": (2, E, None),
      "crm_pipeline": (1, E, None)}, ["https://www.apollo.io/pricing"]),
    ("Clay", "https://www.clay.com", "data", ["global"], "Growth US$495/mês · Pro US$800/mês",
     {"contact_data": (3, "Enriquecimento em cascata", None), "send_email": (1, "Clay Sequencer", None),
      "deliverability": (2, "Aquecimento, aliases, rotação de domínio (segundo a Clay)", None),
      "integrations": (3, E, None), "ai_custom_models": (1, E, None)}, ["https://www.clay.com/pricing"]),
    ("Instantly", "https://instantly.ai", "cold_email", ["global"], "Growth US$47/mês (caixas ilimitadas)",
     {"send_email": (3, E, None), "deliverability": (3, "Aquecimento e caixas ilimitadas", None), "contact_data": (2, "SuperSearch", None),
      "self_serve": (3, E, None), "ai_sdr": (1, "AI agents", None)}, ["https://instantly.ai/pricing"]),
    ("Smartlead", "https://www.smartlead.ai", "cold_email", ["global"], "Base US$39/mês",
     {"send_email": (3, E, None), "deliverability": (3, "Rede de aquecimento, white-label", None), "self_serve": (3, E, None)},
     ["https://www.smartlead.ai/pricing"]),
    ("lemlist", "https://www.lemlist.com", "cold_email", ["global", "fr"], "Email ~US$55–69 · multicanal US$87–109/usuário",
     {"send_email": (3, E, None), "deliverability": (2, "lemwarm", None), "linkedin": (2, "Multicanal", None),
      "contact_data": (2, E, None), "self_serve": (3, E, None)}, ["https://www.lemlist.com/pricing"]),
    ("Cognism", "https://www.cognism.com", "data", ["eu", "uk", "dach"], "Sob consulta",
     {"contact_data": (3, "200M+ registros europeus, celulares verificados (segundo a Cognism)", "https://www.cognism.com/blog/data-providers-uk"),
      "gdpr_eu": (3, "Checagem em 15–16 listas DNC nacionais", "https://www.cognism.com/blog/data-providers-uk")},
     ["https://www.cognism.com/pricing"]),
    ("Lusha", "https://www.lusha.com", "data", ["global"], "Tem plano grátis",
     {"contact_data": (2, "Mais forte nos EUA; Europa irregular", "https://unifygtm.com/explore/b2b-data-providers-european-coverage"),
      "gdpr_eu": (2, "ISO 27701; DNC só UK/EUA no plano Scale", None), "self_serve": (3, E, None)}, ["https://www.lusha.com/pricing/"]),
    ("Kommo", "https://www.kommo.com", "whatsapp_crm", ["br", "global"], "US$20–45/usuário/mês",
     {"whatsapp": (3, "CRM com WhatsApp nativo", "https://nacao.digital/blog/ferramentas-de-whatsapp-marketing-chatbot/"),
      "crm_pipeline": (2, "Funil", None), "ai_sdr": (1, "Agente de IA nos planos altos", None), "self_serve": (3, E, None),
      "mobile": (2, E, None)}, ["https://www.kommo.com/pricing/"]),
    ("Blip", "https://www.blip.ai", "whatsapp_crm", ["br"], "Blip Go R$389/mês · Plus/Super sob consulta",
     {"whatsapp": (3, E, "https://nacao.digital/blog/agentes-de-ia-para-atendimento/"), "ai_sdr": (1, E, None),
      "integrations": (2, E, None)}, ["https://www.blip.ai/planos/"]),
    ("Zenvia", "https://www.zenvia.com", "whatsapp_crm", ["br"], "Starter R$0 + canais R$100/mês; IA a partir de R$600/mês",
     {"whatsapp": (3, E, "https://www.ozapgpt.com.br/melhores-chatbots-para-whatsapp"), "ai_sdr": (1, E, None),
      "integrations": (2, E, None)}, ["https://www.zenvia.com/precos/"]),
    ("respond.io", "https://respond.io", "whatsapp_crm", ["global"], "Starter ~US$79–99 · IA no Growth ~US$159–199/mês",
     {"whatsapp": (3, E, None), "ai_sdr": (2, "AI agents", None), "integrations": (2, E, None), "self_serve": (3, E, None)},
     ["https://respond.io/pricing"]),
    ("RD Station", "https://www.rdstation.com", "suite", ["br"], "Planos Light/Basic/Pro/Advanced",
     {"crm_pipeline": (3, "RD Vendas (antigo RD Station CRM)", "https://www.rdstation.com/precos"),
      "send_email": (2, "E-mail marketing", None), "social_publishing": (1, "Agendamento de posts", None),
      "integrations": (2, "Integração com IA via MCP", None), "self_serve": (2, E, None)}, ["https://www.rdstation.com/precos"]),
    ("Bland AI", "https://www.bland.ai", "voice", ["global"], "~US$0,12–0,14/min + telefonia",
     {"voice": (3, "Agentes de voz programáveis, alto volume", "https://resources.rework.com/tools/ai-agents/best-ai-voice-agents")},
     ["https://www.bland.ai/pricing"]),
    ("Retell AI", "https://www.retellai.com", "voice", ["global"], "a partir de US$0,07/min",
     {"voice": (3, E, None), "self_serve": (3, E, None)}, ["https://www.retellai.com/pricing"]),
    ("Relevance AI", "https://relevanceai.com", "agent_builder", ["global"], "a partir de US$29/mês",
     {"ai_custom_models": (2, "Equipes multiagente, templates", None), "ai_sdr": (2, "Agentes de GTM", None),
      "integrations": (3, "2.000+ integrações", None), "self_serve": (3, E, None)}, ["https://relevanceai.com/pricing"]),
    ("Sprout Social", "https://sproutsocial.com", "social", ["global"], "US$79–399/usuário/mês anual",
     {"social_publishing": (3, E, "https://zapier.com/blog/best-social-media-management-tools/"),
      "social_listening": (3, "Trellis AI", None), "governance": (1, "Aprovações", None)}, ["https://sproutsocial.com/pricing/"]),
    ("Hootsuite", "https://www.hootsuite.com", "social", ["global"], "a partir de US$99/usuário (sem plano grátis)",
     {"social_publishing": (3, "OwlyWriter AI", None), "social_listening": (2, E, None)}, ["https://www.hootsuite.com/plans"]),
    ("Buffer", "https://buffer.com", "social", ["global"], "Grátis 3 canais · US$5/canal",
     {"social_publishing": (2, E, None), "self_serve": (3, E, None)}, ["https://buffer.com/pricing"]),
    ("Metricool", "https://metricool.com", "social", ["global", "es"], "Grátis · US$25/5 marcas",
     {"social_publishing": (3, "IA e acesso MCP no grátis", None), "self_serve": (3, E, None)}, ["https://metricool.com/pricing/"]),
]


S = "pesquisa 27/12/2026 — revisar"
# Concorrentes de Agro, AI e Retail OS e reforços de Fintech, levantados na pesquisa (entram como sugeridos).
# name, site, produtos, categoria, mercados, preço, {capability: (nível, evidência, url)}
RESEARCHED = [
    ("Sette (Bart Digital + A de Agro)", None, ["agro"], "agro_credit", ["br"], None,
     {"agro_cpr": (3, "Pioneira em CPR digital; emissão, assinatura e registro em B3/CERC", "https://app.dealroom.co/companies/bart_digital")}),
    ("Agrotoken", "https://agrotoken.com", ["agro"], "agro_token", ["br", "ar"], None,
     {"agro_token": (3, "230 mil t de grãos tokenizadas até 2024 (~R$350 mi)",
                     "https://www.polibit.io/blog/agricultural-asset-tokenization-brazil-argentina-leading")}),
    ("Traive", "https://traive.com", ["agro"], "agro_credit", ["br"], None,
     {"agro_risk": (3, "Risco e inteligência de crédito agro", "https://www.nativaag.com.br/insights/brazil-agricultural-credit-2026"),
      "agro_funding": (2, "Conecta agro e mercado de capitais", "https://www.nativaag.com.br/insights/brazil-agricultural-credit-2026")}),
    ("Agrolend", None, ["agro"], "agro_credit", ["br"], None,
     {"agro_coop": (2, "Crédito a revendas, cooperativas, indústrias", "https://www.nativaag.com.br/insights/brazil-agricultural-credit-2026"),
      "agro_funding": (2, "Estruturas de funding no mercado de capitais", "https://www.nativaag.com.br/insights/brazil-agricultural-credit-2026")}),
    ("TerraMagna", None, ["agro"], "agro_credit", ["br"], None, {}),
    ("Nagro", None, ["agro"], "agro_credit", ["br"], None, {}),
    ("Agrow", None, ["agro"], "agro_bank", ["br"], None,
     {"agro_account": (2, "Agrow.Pay: conta digital do produtor",
                       "https://finsidersbrasil.com.br/noticias-sobre-fintechs/agrow-chega-ao-mercado-para-ser-a-conta-digital-do-agronegocio")}),
    ("Bradesco E-agro", None, ["agro"], "bank", ["br"], None,
     {"agro_coop": (3, "Marketplace de crédito rural; cooperativas e CNPJ", "https://www.noticiasagricolas.com.br/noticia/415263")}),
    ("Banco do Brasil Broto + Grão Direto", None, ["agro"], "bank", ["br"], None,
     {"agro_barter": (3, "Barter grãos × insumos com cooperativas e tradings", None)}),
    ("Aleph Alpha (PhariaAI, Cohere)", "https://aleph-alpha.com", ["ai"], "sovereign_ai", ["de", "eu"], "Sob consulta",
     {"ai_onprem": (3, "On-prem, nuvem soberana, air-gapped", "https://www.premai.io/blog/sovereign-ai-platforms/"),
      "ai_eu": (3, "STACKIT como opção", "https://stackreview.de/en/enterprise-ai/sovereign-ai/")}),
    ("Langdock", "https://www.langdock.com", ["ai"], "ai_workspace", ["de", "eu"], None,
     {"ai_eu": (2, "Regiões UE em Azure Frankfurt", "https://stackreview.de/en/enterprise-ai/sovereign-ai/"),
      "ai_multimodel": (3, "OpenAI, Anthropic, Google, Mistral", None), "ai_agents": (2, S, None), "ai_rag": (2, S, None)}),
    ("Mistral AI", "https://mistral.ai", ["ai"], "model_provider", ["fr", "de", "eu"], None,
     {"ai_onprem": (2, "Opções de self-hosting", "https://vstorm.co/agentic-ai/ai-platforms/top-5-sovereign-ai-platforms-in-europe-ranked-by-compliance-regional-fit-and-data-control/"),
      "ai_eu": (3, "Acordos com governos da França e Alemanha até 2030", None), "ai_finetune": (2, S, None)}),
    ("Cohere North", "https://cohere.com", ["ai"], "enterprise_ai", ["global"], "Sob consulta (~US$100 mil+/ano)",
     {"ai_onprem": (3, "VPC isolada / air-gapped", "https://coworker.ai/blog/enterprise-ai-pricing-comparison-2026"),
      "ai_agents": (2, S, None), "ai_rag": (3, S, None)}),
    ("Microsoft Copilot Studio", "https://www.microsoft.com/microsoft-copilot/microsoft-copilot-studio", ["ai"], "enterprise_ai",
     ["global"], "US$200/mês por 25 mil créditos",
     {"ai_agents": (3, S, "https://dupple.com/learn/best-enterprise-ai-agents"), "ai_connectors": (3, "Ecossistema Microsoft 365", None),
      "ai_governance": (2, S, None), "ai_price": (2, "Preço público por crédito", None)}),
    ("Glean", "https://www.glean.com", ["ai"], "enterprise_ai", ["global"], "Sem preço público (mediana ~US$99 mil/contrato)",
     {"ai_rag": (3, "Busca corporativa", "https://metronome.com/pricing-index/glean"), "ai_connectors": (3, S, None), "ai_agents": (2, S, None)}),
    ("Dust", "https://dust.tt", ["ai"], "ai_workspace", ["eu", "global"], "~US$29/usuário/mês (a confirmar)",
     {"ai_agents": (3, S, None), "ai_multimodel": (3, S, None), "ai_connectors": (2, S, None), "ai_price": (2, S, None)}),
    ("TOTVS Varejo", "https://www.totvs.com/varejo/", ["retail"], "retail_erp", ["br"], None,
     {"ret_erp": (3, "13 mil+ clientes de varejo", "https://www.totvs.com/varejo/"), "ret_pos": (3, S, None),
      "ret_payments": (2, S, None), "ret_loyalty": (2, S, None), "ret_fiscal": (3, S, None)}),
    ("Linx (Stone)", "https://www.linx.com.br", ["retail"], "retail_erp", ["br"], None,
     {"ret_pos": (3, S, None), "ret_erp": (3, S, None), "ret_payments": (3, "Grupo Stone", None), "ret_banking": (2, S, None)}),
    ("VTEX", "https://vtex.com", ["retail"], "commerce", ["br", "global"], "Sob consulta",
     {"ret_omni": (3, "Varejistas grandes e marketplaces", "https://hackceleration.com/pt/labs/funcionalidades/plataforma-de-ecommerce-b2b"),
      "ret_eu": (2, S, None)}),
    ("Bling", "https://www.bling.com.br", ["retail"], "retail_erp", ["br"], None,
     {"ret_pos": (2, "PDV online com NFC-e", "https://blog.bling.com.br/o-que-e-unified-commerce/"), "ret_erp": (2, S, None),
      "ret_fiscal": (3, S, None)}),
    ("Senior Varejo", "https://www.senior.com.br", ["retail"], "retail_erp", ["br"], None,
     {"ret_pos": (2, S, "https://www.senior.com.br/blog/erp-para-varejo"), "ret_omni": (2, S, None), "ret_fiscal": (3, S, None)}),
    ("Shopify POS", "https://www.shopify.com/pos", ["retail"], "commerce", ["global", "gb", "de"], None,
     {"ret_omni": (3, S, None), "ret_pos": (2, S, None), "ret_payments": (2, S, None), "ret_eu": (3, S, None)}),
    ("Lightspeed", "https://www.lightspeedhq.com", ["retail"], "commerce", ["gb", "de", "eu"], None,
     {"ret_pos": (3, S, "https://www.cfainstitute.org/sites/default/files/docs/insights/events/research-challenge/rc-2026-winning-written-report-university-of-waterloo.pdf"),
      "ret_eu": (3, S, None), "ret_payments": (2, S, None)}),
    ("Adyen (unified commerce)", "https://www.adyen.com", ["retail"], "payments", ["global", "gb", "de", "br"], None,
     {"ret_payments": (3, "Uma base para loja, online e dados", "https://www.adyen.com/en_GB/knowledge-hub/unified-commerce-a-practical-guide"),
      "ret_eu": (3, S, None)}),
    ("Unzer", "https://www.unzer.com", ["retail"], "payments", ["de", "eu"], None,
     {"ret_payments": (2, "85 mil+ lojistas na Europa", "https://www.unzer.com/en/knowledge/articles/best-unified-commerce-providers/"),
      "ret_eu": (3, S, None)}),
    ("Dock", "https://dock.tech", ["fintech", "retail"], "baas", ["br", "latam"], None,
     {"fin_account": (3, "Banco digital white label por APIs", "https://dock.tech/fluid/blog/banking/banco-digital-white-label/"),
      "fin_cards": (3, S, None), "fin_license": (3, "Compliance e regulação pelo provedor", None)}),
]


SITE = "binaryxz.com/fintech-os (27/12/2026)"
# Nível da Binary no Fintech OS, com evidência pública e material comercial próprio. Só preenche onde
# ninguém avaliou ainda (nunca sobrescreve um nível registrado por diretor).
OWN_LEVELS = {
    "fin_account": (2, f"Conta digital declarada ({SITE}); 35+ modelos prontos no material de vendas Europa"),
    "fin_pix": (2, f"Pix e boletos declarados ({SITE})"),
    "fin_cards": (2, f"Cartões declarados ({SITE})"),
    "fin_credit": (2, f"Crédito com regras do cliente, análise com parceiro ({SITE})"),
    "fin_license": (1, f"Sem licença própria: 'serviços regulados são prestados por parceiros autorizados' ({SITE}); parceiro não nomeado"),
    "fin_app": (1, f"Produto sob medida, sem white label pronto; implantação média de 90 dias ({SITE}; roteiro de vendas BR)"),
    "fin_api": (0, f"Nenhuma documentação pública de API/SDK no site ({SITE})"),
    "fin_eu": (1, f"Multimoedas (Euro, Libra) declarado; sem evidência de IBAN/e-money próprio ou de parceiro EMI ({SITE})"),
    "fin_price": (1, "Sem preço público ('condições em proposta'); setup a partir de R$ 30 mil no roteiro de vendas BR"),
}

# Item com preço na planilha do time => o concorrente oferece o serviço.
PRICING_CAPS = {"cartao": "fin_cards", "taxa_cartao": "fin_acquiring", "taxa_pix": "fin_pix", "taxa_boleto": "fin_pix",
                "ted": "fin_pix", "pagamento_contas": "fin_pix", "abertura_pf": "fin_account", "abertura_pj": "fin_account",
                "conta_ativa": "fin_account", "escrow": "fin_escrow", "caas": "fin_credit"}

# Lista do agent_audit_ads (data/competitors.csv): Instagram e concorrentes que faltavam.
ADS_LIST = [
    ("Idez", "idezdigital", None, ["fintech"]), ("Paytime", "paytimebr", None, ["fintech"]),
    ("Hiperbanco", "hiperbanco", None, ["fintech"]),
    ("Mestres da Web", "mestresdaweb", "https://mestresdaweb.com.br", ["tech_ops"]),
    ("WEB7 Digital", "agenciaweb7digital", "https://agenciaweb7.com.br", ["tech_ops"]),
    ("Fraktal Software", "fraktalsoftwares", "https://fraktalsoftwares.com.br", ["tech_ops"]),
    ("Crosoften", None, "https://crosoften.com", ["tech_ops"]),
    ("Mettapay", "mettapay", "https://mettapay.com.br", ["fintech"]),
    ("Finuse", None, None, ["fintech"]),
]
EXTRA_RESEARCH = {"QI Tech": {"fin_license": (3, "QI SCD: sociedade de crédito direto autorizada pelo BCB — revisar", None)}}


def _caps(db: Db, ws: Workspace) -> int:
    have = set(db.scalars(select(Capability.key).where(Capability.workspace_id == ws.id)))
    rows = list(PRODUCT_CAPABILITIES) + [("sales_platform", "sp_" + k, a, l, w, o, e) for k, a, l, w, o, e in CAPABILITIES]
    n = 0
    existing = {c.key: c for c in db.scalars(select(Capability).where(Capability.workspace_id == ws.id))}
    for key, (lvl, ev) in OWN_LEVELS.items():
        c = existing.get(key)
        if c is not None and c.our_level is None:
            c.our_level, c.our_evidence = lvl, ev
    rows = [(p, k, a, l, w, OWN_LEVELS.get(k, (o, e))[0] if o is None else o, OWN_LEVELS.get(k, (o, e))[1] if o is None else e)
            for p, k, a, l, w, o, e in rows]
    for product, key, area, label, weight, our, ev in rows:
        if key not in have:
            db.add(Capability(workspace_id=ws.id, key=key, product=product, area=area, label=label, weight=weight,
                              our_level=our, our_evidence=ev))
            n += 1
    return n


def add_standard_sources(db, ws, c: Competitor, instagram: str | None) -> None:
    """Notícias (GDELT pelo nome) sempre; Instagram quando houver perfil."""
    from bx.radar.sources import gdelt_url, ig_username
    have = set(db.scalars(select(CompetitorSource.url).where(CompetitorSource.competitor_id == c.id)))  # autoflush vê pendentes
    urls = [("news", gdelt_url(c.name))]
    if ig_username(instagram):
        urls.append(("instagram", f"https://www.instagram.com/{ig_username(instagram)}/"))
    for kind, u in urls:
        if u not in have:
            db.add(CompetitorSource(workspace_id=ws.id, competitor_id=c.id, kind=kind, url=u))


def _caps_for(db, ws, c: Competitor, caps: dict) -> None:
    have = set(db.scalars(select(CompetitorCapability.capability_key).where(CompetitorCapability.competitor_id == c.id)))
    for key, (lvl, ev, url) in (caps or {}).items():
        if key not in have:
            db.add(CompetitorCapability(workspace_id=ws.id, competitor_id=c.id, capability_key=key, level=lvl, evidence=ev,
                                        evidence_url=url, updated_by="seed"))


def _add(db, ws, have, *, name, website, products, category, markets, status, price=None, caps=None, extra=(), **kw) -> bool:
    if name.lower() in have:
        # já existe (ex.: veio da planilha): soma produtos e evidências da pesquisa, sem mexer no status
        c = db.scalar(select(Competitor).where(Competitor.workspace_id == ws.id, func.lower(Competitor.name) == name.lower()))
        c.products = list(dict.fromkeys((c.products or []) + products))
        c.price_note = c.price_note or price
        _caps_for(db, ws, c, caps)
        return False
    c = Competitor(workspace_id=ws.id, name=name, website=website, category=category, products=products, markets=markets,
                   status=status, price_note=price, **kw)
    db.add(c)
    db.flush()
    urls = {}
    for kind, u in ([("homepage", website)] if website else []) + [("pricing", u) for u in extra]:
        urls.setdefault(u, kind)
    for u, kind in urls.items():
        db.add(CompetitorSource(workspace_id=ws.id, competitor_id=c.id, kind=kind, url=u))
    add_standard_sources(db, ws, c, kw.get("instagram"))
    _caps_for(db, ws, c, caps)
    have.add(name.lower())
    return True


def seed_radar(db: Db, ws: Workspace) -> dict:
    """Idempotente. Planilhas do time e lista do chat → `tracked` (monitorados); pesquisa → `suggested`."""
    added = {"capabilities": _caps(db, ws), "tracked": 0, "suggested": 0}
    db.flush()
    # a própria Binary entra como referência de comparação (notícias, Instagram, site); não aparece como concorrente
    if not db.scalar(select(Competitor.id).where(Competitor.workspace_id == ws.id, Competitor.category == "self")):
        b = Competitor(workspace_id=ws.id, name="Binary XZ", website="https://binaryxz.com", category="self",
                       products=list(PRODUCTS), markets=["br", "gb", "de"], status="tracked",
                       notes="Referência própria para a comparação. Cadastre o Instagram da Binary aqui.")
        db.add(b)
        db.flush()
        db.add(CompetitorSource(workspace_id=ws.id, competitor_id=b.id, kind="homepage", url="https://binaryxz.com"))
        add_standard_sources(db, ws, b, None)
    have = {n.lower() for n in db.scalars(select(Competitor.name).where(Competitor.workspace_id == ws.id))}
    for c in json.loads((Path(__file__).parent / "data" / "planilhas.json").read_text()):
        notes = "\n".join(c["notes"] + [f"Origem: {o}" for o in c["origin"]])
        ok = _add(db, ws, have, name=c["name"], website=c.get("website"), products=c["products"], category=c.get("category", "baas"),
                  markets=c["markets"], status="tracked", country=c.get("country"), instagram=c.get("instagram"),
                  priority=bool(c.get("priority")), pricing=c["pricing"], notes=notes)
        added["tracked"] += ok
    for c in db.scalars(select(Competitor).where(Competitor.workspace_id == ws.id, Competitor.category != "self")):
        derived = {PRICING_CAPS[k]: (2, f"Cobra '{k}' na tabela de preços da planilha do time", None)
                   for k in (c.pricing or {}) if k in PRICING_CAPS}
        derived.update(EXTRA_RESEARCH.get(c.name, {}))
        if derived:
            _caps_for(db, ws, c, derived)
    for name, handle, site, prods in ADS_LIST:
        ig = f"https://www.instagram.com/{handle}/" if handle else None
        c = db.scalar(select(Competitor).where(Competitor.workspace_id == ws.id, func.lower(Competitor.name) == name.lower()))
        if c is None:
            added["tracked"] += _add(db, ws, have, name=name, website=site, products=prods, category="software_house"
                                     if prods == ["tech_ops"] else "baas", markets=["br"], status="tracked", instagram=ig,
                                     notes="Origem: agent_audit_ads (data/competitors.csv)" +
                                     ("" if site else " — site a confirmar"))
        elif ig and not c.instagram:
            c.instagram = ig
            db.flush()
            add_standard_sources(db, ws, c, ig)
    me = db.scalar(select(Competitor).where(Competitor.workspace_id == ws.id, Competitor.category == "self"))
    if me is not None:
        if not me.instagram:
            me.instagram = "https://www.instagram.com/binary_xz/"
            db.flush()
            add_standard_sources(db, ws, me, me.instagram)
        if not me.pricing:
            me.pricing = {"setup_brl": 30000}
            me.price_note = "Fintech OS a partir de R$ 30 mil; Tech Operations a partir de R$ 14 mil (roteiro de vendas BR)"
    for name, site, prods, cat, markets, price, caps in RESEARCHED:
        added["suggested"] += _add(db, ws, have, name=name, website=site, products=prods, category=cat, markets=markets,
                                   status="suggested", price=price, caps=caps, notes="Pesquisa de 27/12/2026 — confirmar.")
    for name, site, cat, markets, price, caps, extra in COMPETITORS:
        added["suggested"] += _add(db, ws, have, name=name, website=site, products=["sales_platform"], category=cat,
                                   markets=markets, status="suggested", price=price, extra=extra,
                                   caps={"sp_" + k: v for k, v in caps.items()},
                                   notes="Benchmark do sistema comercial — pesquisa de 27/12/2026.")
    db.flush()
    return added
