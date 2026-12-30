"""Atuações do executor: o que cada agente faz, com quantidade, horário, ferramenta, credencial, teto e meta.

Tirado dos repositórios de origem (agent_monitor, agent_monitor_core, agentic_prospeccao_europa, momentum,
deepfake/fabrica, omnichannel_integrated, agent_audit_ads, docs/prospeccao-fintech). Cada número tem a origem.

- `tarefas` vira o plano v1 (autor "seed"). A sessão Claude propõe versões novas; o validador recusa qualquer
  quantidade acima de `tetos` e qualquer tipo desconhecido. Teto é trava de código, não sugestão.
- `executor`: `binary_plat` (Binary plat executa com o histórico), `plataforma` (cálculo determinístico),
  `legado` (o agente de origem ainda envia; a plataforma confere se rodou), `opus` (só vídeo: a sessão Claude faz).
- `credenciais`: só NOMES. Valor fica no cofre do ambiente que roda aquela parte, nunca no repositório nem na env
  pública do Flux. `onde`: `plataforma` (este servidor precisa) ou `legado` (o agente de origem já usa).
- `metas`: `origem` diz de onde veio o número; "sugestão inicial" = não havia meta escrita no repositório.
"""
from __future__ import annotations

UTEIS = "1-5"
SP, DUBLIN = "America/Sao_Paulo", "Europe/Dublin"

TIPOS = {
    "medir_metas": {"executor": "plataforma", "risco": "R0", "descricao": "Mede as métricas da atuação (scanner + relatos do legado) e compara com as metas."},
    "atualizar_aprendizados": {"executor": "plataforma", "risco": "R0", "descricao": "Lê o último scanner e grava no banco de aprendizado as aberturas que convertem e as que dão problema, com evidência."},
    "sincronizar_rag": {"executor": "binary_plat", "risco": "R0", "descricao": "Envia o banco de aprendizado ativo para a coleção RAG da atuação na Binary plat."},
    "rascunhar_respostas": {"executor": "binary_plat", "risco": "R2", "descricao": "Escreve a próxima mensagem de cada conversa (esperando nós ou sem resposta deles) usando aprendizados + RAG; vai para a outbox aguardando aprovação."},
    "fila_ligacoes": {"executor": "plataforma", "risco": "R3", "descricao": "Monta a fila de ligações (etiqueta ligar ou resposta positiva, sem nao-ligar) dentro do horário e das tentativas; outbox aguardando aprovação."},
    "gerar_pautas": {"executor": "binary_plat", "risco": "R3", "descricao": "Gera pautas e legendas por marca a partir do que performou; outbox aguardando o aprovado do dono."},
    "video_opus": {"executor": "opus", "risco": "R3", "descricao": "Produção de vídeo: fica aguardando a sessão Claude (Opus) rodar a fábrica (/play)."},
    "verificar_legado": {"executor": "legado", "risco": "R0", "descricao": "Confere se o agente de origem relatou a métrica do dia (envio continua no legado até a outbox ser homologada)."},
    "enriquecer_prospeccao": {"executor": "plataforma", "risco": "R1", "descricao": "Enriquece o próximo lote de leads da prospecção BR (busca com fonte)."},
    "relatorio_diario": {"executor": "binary_plat", "risco": "R0", "descricao": "Resumo do dia: metas × realizado, o que mudar amanhã."},
}

BINARY_PLAT = {"nome": "BX_BINARY_PLAT_KEY", "onde": "plataforma", "uso": "chat/completions, RAG e prompts da Binary plat"}
CHATWOOT_PLAT = {"nome": "BX_CHATWOOT_TOKEN", "onde": "plataforma", "uso": "scanner ao vivo (leitura)"}


def _t(id, tipo, quantidade=None, dias=UTEIS, horarios=None, intervalo_min=None, janela=None, **params):
    ag = {"dias": dias}
    if horarios:
        ag["horarios"] = horarios
    if intervalo_min:
        ag["intervalo_min"], ag["janela"] = intervalo_min, janela
    return {"id": id, "tipo": tipo, "executor": TIPOS[tipo]["executor"], "quantidade": quantidade, "agenda": ag,
            "params": params, "ativa": True}


def _m(metrica, alvo, direcao="min", periodo="dia", unidade="", origem=""):
    return {"metrica": metrica, "alvo": alvo, "direcao": direcao, "periodo": periodo, "unidade": unidade, "origem": origem}


GABRIEL = "[@Gabriel](mention://user/2/Gabriel)"
NOTA_BR = {"59": GABRIEL, "*": "[@Aline](mention://user/31/Aline)"}

ATUACOES: list[dict] = [
    # ================================================================ BINARY
    {
        "id": "binary_sdr_whatsapp", "workspace": "binary", "nome": "SDR WhatsApp Binary BR (Aline)", "fuso": SP,
        "repos": ["agent_monitor"], "rotinas": ["binary_manha_sdr", "binary_respostas_2h", "binary_antigolpe"],
        "escopo_scanner": {"contas": [2], "canais": ["Whatsapp", "Api"]},
        "ferramentas": ["WhatsApp Cloud API da Meta (templates utility, via Chatwoot)", "Chatwoot conta 2 (caixas 59, 58, 66, 107, 105)",
                        "Binary plat (rascunho e análise; antes Claude)", "SMTP (relatório)"],
        "credenciais": [{"nome": "META_WHATSAPP_TOKEN", "onde": "legado"},
                        {"nome": "CHATWOOT_API_TOKEN", "onde": "legado"}, CHATWOOT_PLAT, BINARY_PLAT,
                        {"nome": "SMTP_PASSWORD", "onde": "legado"}],
        "tetos": {"rascunhar_respostas": 200, "verificar_legado": 400},
        "tarefas": [
            _t("medir", "medir_metas", horarios=["09:30"]),
            _t("aprender", "atualizar_aprendizados", horarios=["09:33"]),
            _t("rag", "sincronizar_rag", horarios=["09:35"]),
            _t("respostas_111", "rascunhar_respostas", 30, intervalo_min=20, janela="09:47-20:50", alvo="esperando_nos", caixas={"2": [111]},
               nota_para=NOTA_BR,
               regra="roteiro E1 a E5 na ordem, uma etapa por mensagem. Quem já conversou antes (recuperação) não repete o começo: cite o projeto "
                     "e pergunte se segue o interesse. Recusa: agradeça uma vez. Bet: só operação regulamentada."),
            _t("caixa_new", "rascunhar_respostas", 20, intervalo_min=60, janela="09:50-18:50", alvo="esperando_nos", caixas={"2": [59]},
               nota_para=NOTA_BR, aviso="Caixa new: é só sugestão, a resposta é sua.",
               regra="conversa em andamento com o dono: responda ao ponto exato, sem recomeçar roteiro"),
            _t("outras_caixas", "rascunhar_respostas", 10, intervalo_min=60, janela="09:55-18:55", alvo="esperando_nos", caixas={"2": [66, 107, 58]},
               nota_para=NOTA_BR, aviso="Lead de outra caixa: a regra é só listar. Aprove apenas se quiser responder por aqui.",
               regra="lead de outra caixa: sugira só o próximo passo"),
            _t("relatorio", "relatorio_diario", horarios=["18:10"]),
        ],
        "metas": [
            _m("agendamentos", 3, origem="agent_monitor PLAYBOOK: meta 3 agendamentos/dia"),
            _m("primeira_resposta_min", 20, "max", unidade="min", origem="agent_monitor: leads esperando 20+ min"),
            _m("esperando_resposta", 5, "max", origem="scanner: 5+ esperando = problema"),
            _m("taxa_falha", 0.20, "max", origem="agent_monitor: FAILED > 20% para os leads novos"),
            _m("taxa_resposta_humana", 0.08, origem="scanner/Core: resposta ≥ 8% = abertura boa"),
            _m("disparos", 400, "max", origem="agent_monitor: ~400/dia em lotes de 50"),
        ],
    },
    {
        "id": "europa_whatsapp", "workspace": "binary", "nome": "Prospecção Europa · WhatsApp consent-first", "fuso": DUBLIN,
        "repos": ["agentic_prospeccao_europa"], "rotinas": ["europa_dispatch"],
        "escopo_scanner": {"contas": [8], "canais": ["Whatsapp"]},
        "ferramentas": ["Companies House, FCA, CRO, OpenCorporates (descoberta)", "WhatsApp Cloud +353 (Meta)",
                        "Chatwoot conta 8 caixa 101", "Twenty CRM", "Cal.com/Calendly (agenda)", "Binary plat"],
        "credenciais": [{"nome": n, "onde": "legado"} for n in (
            "COMPANIES_HOUSE_API_KEY", "FCA_API_KEY", "OPENCORPORATES_API_TOKEN", "META_ACCESS_TOKEN", "META_WABA_ID",
            "META_PHONE_NUMBER_ID", "CHATWOOT_API_TOKEN", "TWENTY_API_TOKEN", "CALCOM_API_KEY", "OPTOUT_SECRET")] + [BINARY_PLAT],
        "tetos": {"rascunhar_respostas": 100, "verificar_legado": 400},
        "tarefas": [
            _t("medir", "medir_metas", horarios=["09:20"]),
            _t("aprender", "atualizar_aprendizados", horarios=["09:22"]),
            _t("rag", "sincronizar_rag", horarios=["09:25"]),
            _t("respostas", "rascunhar_respostas", 20, intervalo_min=15, janela="09:00-17:30", alvo="esperando_nos", caixas={"8": [101]},
               nota_para={"*": GABRIEL},
               regra="sempre em inglês, tom humano, assina 'Aline from Binary XZ'. Pediu os modelos: descreva os 3 e mande o link de agenda. "
                     "Interesse: diga que está passando para o Gabriel, com o link de agenda. Negativo: educado e encerra, sem oferta."),
            _t("relatorio", "relatorio_diario", horarios=["17:30"]),
        ],
        "metas": [
            _m("reunioes", 3, origem="europa settings.yaml: goal_meetings_per_day 3"),
            _m("disparos", 400, "max", origem="europa settings.yaml: daily_target 400 (× tier 0,8)"),
            _m("taxa_optout", 0.03, "max", origem="europa guardrails max_opt_out_rate"),
            _m("taxa_bloqueio", 0.01, "max", origem="europa guardrails max_block_rate"),
            _m("taxa_falha", 0.10, "max", origem="europa blocks.max_fail_rate"),
            _m("esperando_resposta", 5, "max", origem="scanner"),
        ],
    },
    {
        "id": "email_vendas", "workspace": "binary", "nome": "E-mail de vendas (Chatwoot + Europa)", "fuso": SP,
        "repos": ["agentic_prospeccao_europa", "omnichannel_integrated"], "rotinas": ["europa_dispatch"],
        "escopo_scanner": {"contas": [2, 3, 8], "canais": ["Email"]},
        "ferramentas": ["Chatwoot caixas de e-mail (35 Vendas, 70 Adm)", "Brevo/SMTP + IMAP (Europa)", "Binary plat"],
        "credenciais": [{"nome": n, "onde": "legado"} for n in ("BREVO_API_KEY", "SMTP_PASSWORD", "IMAP_PASSWORD")] + [BINARY_PLAT],
        "tetos": {"rascunhar_respostas": 50, "verificar_legado": 300},
        "tarefas": [
            _t("medir", "medir_metas", horarios=["09:30"]),
            _t("pendentes", "rascunhar_respostas", 20, intervalo_min=120, janela="09:00-18:00", alvo="esperando_nos"),
            _t("envio_eu", "verificar_legado", 300, horarios=["16:00"], metrica="emails",
               regra="rampa 50→300/dia a partir do warmup; bounce > 2% para; ≥ 45 s entre e-mails"),
        ],
        "metas": [
            _m("emails", 300, "max", origem="europa settings.yaml email.max_per_day"),
            _m("taxa_bounce", 0.02, "max", origem="europa settings.yaml email.max_bounce_rate"),
            _m("primeira_resposta_min", 240, "max", unidade="min", origem="sugestão inicial"),
        ],
    },
    {
        "id": "voz_ligacoes", "workspace": "binary", "nome": "Ligações com IA (Aline · omnichannel)", "fuso": SP,
        "repos": ["omnichannel_integrated"], "rotinas": ["voz_rodada"],
        "escopo_scanner": {"contas": [2, 8], "canais": ["Whatsapp"]},
        "ferramentas": ["WhatsApp Calling API (Meta)", "ElevenLabs (agente de voz)", "conector voz (Portainer)",
                        "Chatwoot etiquetas ligar/nao-ligar/ligacao-*"],
        "credenciais": [{"nome": n, "onde": "legado"} for n in (
            "META_TOKEN_BM1", "META_TOKEN_BM2", "ELEVENLABS_API_KEY", "ELEVENLABS_WEBHOOK_SECRET", "OMNICHANNEL_API_TOKEN",
            "PORTAINER_API_KEY")],
        "tetos": {"fila_ligacoes": 40},
        "tarefas": [
            _t("fila", "fila_ligacoes", 20, intervalo_min=60, janela="10:00-18:00", max_tentativas=3, simultaneas=2,
               regra="só com permissão de chamada na Meta; nao-ligar honrado; agente se identifica como IA"),
            _t("medir", "medir_metas", horarios=["18:20"]),
        ],
        "metas": [
            _m("ligacoes_feitas", 5, origem="sugestão inicial (scanner: 1 feita, 148 bloqueadas em 30 dias)"),
            _m("ligacoes_bloqueadas", 0, "max", origem="scanner: bloqueada = sem permissão de chamada"),
        ],
    },
    {
        "id": "social_selling", "workspace": "binary", "nome": "Social selling Instagram (Momentum)", "fuso": SP,
        "repos": ["momentum"], "rotinas": ["momentum_play"],
        "escopo_scanner": {"contas": [2], "canais": ["Instagram"]},
        "ferramentas": ["Apify (comentários de concorrentes)", "Instagram Graph API (DM dentro de 24 h)",
                        "Chatwoot Agent Bot SDR", "Binary plat como SDR_API_URL (OpenAI-compatível)"],
        "credenciais": [{"nome": n, "onde": "legado"} for n in (
            "APIFY_TOKEN", "IG_ACCESS_TOKEN", "IG_USER_ID", "META_APP_SECRET", "CHATWOOT_API_TOKEN", "SDR_API_KEY")],
        "tetos": {"rascunhar_respostas": 40, "verificar_legado": 40},
        "tarefas": [
            _t("play", "verificar_legado", 40, horarios=["11:00"], metrica="dms",
               regra="fila com score ≥ 35; até 40 DMs/dia; coleta 20 posts × 150 comentários por concorrente"),
            _t("pendentes", "rascunhar_respostas", 15, intervalo_min=120, janela="09:00-19:00", alvo="esperando_nos"),
            _t("medir", "medir_metas", horarios=["19:10"]),
        ],
        "metas": [
            _m("dms", 40, "max", origem="momentum config outreach.dailyLimit"),
            _m("reunioes", 1, origem="sugestão inicial"),
            _m("primeira_resposta_min", 197, "max", unidade="min", origem="scanner: hoje 198 min no Instagram; baixar"),
        ],
    },
    {
        "id": "social_conteudo", "workspace": "binary", "nome": "Conteúdo e vídeo (fábrica deepfake)", "fuso": SP,
        "repos": ["deepfake"], "rotinas": ["plataforma_social"],
        "ferramentas": ["fábrica (/play)", "ElevenLabs (voz)", "Instagram/YouTube (publicação)", "Binary plat (pautas e legendas)",
                        "Claude Opus (vídeo)"],
        "credenciais": [{"nome": n, "onde": "legado"} for n in ("ELEVENLABS_API_KEY", "META_APP_SECRET", "UPLOAD_POST_API_KEY",
                                                                  "token YouTube (login por código)")] + [BINARY_PLAT],
        "marcas_regras": {
            "binaryxz-br": "Instagram Brasil: vitrine de produto, tecnologia e cases, em português. Nada de conteúdo informativo ou dica.",
            "binaryxz-eu": "Instagram Europa: a mesma vitrine, escrita em inglês, com euro e dólar. Nunca citar Pix.",
            "binaryxz-yt": "YouTube, vídeo principal de 4 a 10 minutos: história de empresa ou passo a passo de negócio, roteiro próprio, fato com fonte.",
            "binaryxz-yts": "YouTube Shorts de 20 a 60 segundos sobre negócios e fintech, cada um com um gancho próprio."},
        "tetos": {"gerar_pautas": 7, "video_opus": 7},
        "tarefas": [
            _t("pautas_youtube", "gerar_pautas", 5, dias="1-7", horarios=["06:00"], marcas={"binaryxz-yt": 1, "binaryxz-yts": 4}),
            _t("pautas_instagram", "gerar_pautas", 2, dias="1,3,5", horarios=["06:05"], marcas={"binaryxz-br": 1, "binaryxz-eu": 1}),
            _t("video", "video_opus", 5, dias="1-7", horarios=["08:30"], marcas={"binaryxz-yt": 1, "binaryxz-yts": 4},
               regra="a produção do vídeo depende da fábrica, que não está neste servidor. Binary IG e produto novo só com o 'aprovado' do dono"),
        ],
        "metas": [_m("posts", 7, "max", origem="fábrica brands/*: posts_por_dia_max (br 2, eu 1, yt 1, yts 3)")],
    },
    {
        "id": "prospeccao_br", "workspace": "binary", "nome": "Prospecção Brasil (base de CNPJ)", "fuso": SP,
        "repos": ["docs/prospeccao-fintech"], "rotinas": ["prospeccao_br"],
        "ferramentas": ["Receita Federal (dados abertos)", "Brave Search (enriquecimento com fonte)", "Binary plat (juiz opcional)"],
        "credenciais": [{"nome": "BX_BRAVE_KEY", "onde": "plataforma"}],
        "tetos": {"enriquecer_prospeccao": 200},
        "tarefas": [_t("enriquecer", "enriquecer_prospeccao", 25, horarios=["08:15"])],
        "metas": [_m("leads_enriquecidos", 25, origem="ICP lote_enriquecimento 25")],
    },
    {
        "id": "prospeccao_agro", "workspace": "binary", "nome": "Prospecção Agro OS (cooperativas, revendas, tradings)", "fuso": SP,
        "repos": ["docs/prospeccao-fintech (mesma esteira)"], "rotinas": ["prospeccao_agro"],
        "ferramentas": ["Receita Federal (CNAEs do agro: atacado de grãos, insumos, armazéns gerais, FIAGRO)",
                        "Brave Search (enriquecimento com fonte)", "Binary plat (juiz opcional e rascunho)"],
        "credenciais": [{"nome": "BX_BRAVE_KEY", "onde": "plataforma"}],
        "tetos": {"enriquecer_prospeccao": 120},
        "tarefas": [
            _t("enriquecer", "enriquecer_prospeccao", 20, horarios=["08:20"], vertical="agro",
               regra="só Brasil; capital ≥ R$ 500 mil; 5+ anos; cooperativa, revenda, trading, armazém ou agtech; "
                     "decisor de crédito/financeiro; nada de abordagem em pico de plantio/colheita da região"),
            _t("medir", "medir_metas", horarios=["18:05"]),
        ],
        "metas": [
            _m("leads_enriquecidos", 20, origem="ICP Agro OS: lote diário inicial (ajuste na tela)"),
            _m("reunioes", 1, periodo="semana", origem="vertical Agro OS: 1 reunião/semana"),
        ],
    },
    {
        "id": "prospeccao_retail", "workspace": "binary", "nome": "Prospecção Retail OS (varejo omnichannel e parceiros)", "fuso": SP,
        "repos": ["docs/prospeccao-fintech (mesma esteira)"], "rotinas": ["prospeccao_retail"],
        "ferramentas": ["Receita Federal (CNAEs do varejo e de integradores/agências de e-commerce)",
                        "Brave Search (enriquecimento: site, loja online, marketplace)", "Binary plat (juiz opcional e rascunho)"],
        "credenciais": [{"nome": "BX_BRAVE_KEY", "onde": "plataforma"}],
        "tetos": {"enriquecer_prospeccao": 120},
        "tarefas": [
            _t("enriquecer", "enriquecer_prospeccao", 20, horarios=["08:25"], vertical="retail",
               regra="parceiros primeiro (agência/integrador = proposta de parceria); varejista só com canal digital ativo; "
                     "capital R$ 50 mil a R$ 20 mi; evitar Black Friday, Natal e Dia das Mães"),
            _t("medir", "medir_metas", horarios=["18:08"]),
        ],
        "metas": [
            _m("leads_enriquecidos", 20, origem="ICP Retail OS: lote diário inicial (ajuste na tela)"),
            _m("parceiros_novos", 2, periodo="mes", origem="vertical Retail OS: priorizar parceiros/agências"),
        ],
    },
    {
        "id": "audit_ads", "workspace": "binary", "nome": "Auditoria de tráfego pago", "fuso": SP,
        "repos": ["agent_audit_ads"], "rotinas": ["audit_ads"],
        "ferramentas": ["Meta Ads API", "Apify/SerpAPI (concorrentes, 28+ dias)", "Chatwoot ([COD:A07])", "Twenty", "Binary plat (IA_URL)"],
        "credenciais": [{"nome": n, "onde": "legado"} for n in (
            "META_ACCESS_TOKEN", "META_AD_ACCOUNT_ID", "APIFY_TOKEN", "SERPAPI_KEY", "TWENTY_API_KEY", "CHATWOOT_API_TOKEN", "IA_KEY")],
        "tetos": {"verificar_legado": 1},
        "tarefas": [_t("semanal", "verificar_legado", 1, dias="1", horarios=["08:00"], metrica="relatorio_auditoria")],
        "metas": [_m("taxa_atribuicao", 0.80, periodo="semana", origem="agent_audit_ads: atribuição < 80% é o 1º problema")],
    },
    # ================================================================ CORE
    {
        "id": "core_outbound", "workspace": "core", "nome": "Core · outbound WhatsApp para escritórios", "fuso": SP,
        "repos": ["agent_monitor_core"], "rotinas": ["core_disparo_manha", "core_respostas_hora", "core_experimentos"],
        "escopo_scanner": {"contas": [9], "canais": ["Whatsapp"]},
        "ferramentas": ["WhatsApp Cloud (caixa 112)", "Chatwoot conta 9", "Meta (templates)", "Binary plat"],
        "credenciais": [{"nome": n, "onde": "legado"} for n in ("META_WHATSAPP_TOKEN", "CHATWOOT_API_TOKEN", "CORE_TIER")] + [CHATWOOT_PLAT, BINARY_PLAT],
        "tetos": {"rascunhar_respostas": 300, "verificar_legado": 700},
        "tarefas": [
            _t("medir", "medir_metas", horarios=["09:30", "17:37"]),
            _t("aprender", "atualizar_aprendizados", horarios=["09:33", "17:40"]),
            _t("rag", "sincronizar_rag", horarios=["09:35"]),
            _t("respostas", "rascunhar_respostas", 30, intervalo_min=20, janela="09:37-18:40", alvo="esperando_nos", caixas={"9": [112]},
               regra="objetivo: o escritório mandar, ele mesmo, CNPJ e e-mail para a minuta. Nunca citar nem confirmar dado da Receita. Sem call nem "
                     "reunião. 'Não tenho interesse': pergunte o motivo uma vez. Desconfiança: transparência sobre o cadastro público de CNPJ. "
                     "Bloqueio judicial ou SISBAJUD: responda só NAO_ENVIAR."),
            _t("retomada", "rascunhar_respostas", 30, intervalo_min=60, janela="10:37-17:37", alvo="janela_sem_retorno", caixas={"9": [112]},
               regra="dentro das 24 h: um benefício que ainda não foi dito, frase curta, e o pedido de CNPJ e e-mail para a minuta"),
            _t("relatorio", "relatorio_diario", horarios=["18:45"]),
        ],
        "metas": [
            _m("minutas", 3, origem="rotina Core: 3 escritórios por dia mandam CNPJ e e-mail"),
            _m("lidos", 700, origem="agent_monitor_core PLAYBOOK: meta de 700 lidos/dia"),
            _m("primeira_resposta_min", 60, "max", unidade="min", origem="Core: responder escritório em < 1 h"),
            _m("esperando_resposta", 5, "max", origem="scanner"),
            _m("taxa_reclamacao", 0.01, "max", origem="Core: reclamação ≥ 2% mata o braço; alerta em 1%"),
            _m("taxa_optout", 0.03, "max", origem="Core/Europa guardrail"),
            _m("taxa_resposta_humana", 0.08, origem="Core: resposta ≥ 8% = abertura boa"),
        ],
    },
    {
        "id": "core_lista", "workspace": "core", "nome": "Core · motor de lista (CNPJ escritórios)", "fuso": SP,
        "repos": ["agent_monitor_core", "docs"], "rotinas": ["core_motor_cnpj"],
        "ferramentas": ["Receita Federal (dados abertos)"], "credenciais": [],
        "tetos": {"verificar_legado": 5000},
        "tarefas": [_t("base", "verificar_legado", 5000, horarios=["09:00"], metrica="base_restante",
                       regra="< 5.000 na fila → gerar lista nova (gerador ausente no repositório docs: recuperar)")],
        "metas": [_m("base_restante", 5000, origem="Core PLAYBOOK: repor quando < 5.000")],
    },
    {
        "id": "core_conteudo", "workspace": "core", "nome": "Core · conteúdo e vídeo", "fuso": SP,
        "repos": ["deepfake"], "rotinas": ["plataforma_social"],
        "ferramentas": ["fábrica (/play) marca core-pt", "Binary plat (pautas)", "Claude Opus (vídeo)"],
        "credenciais": [{"nome": "ELEVENLABS_API_KEY", "onde": "legado"}, BINARY_PLAT],
        "marcas_regras": {
            "core-pt": "Instagram da Core: notícia tributária ou de estrutura internacional, fato com fonte (lei, órgão oficial ou veículo). CTA 'Comenta CORE'. "
                       "Nunca 'não pagar imposto', '0% de imposto' ou blindagem. Nunca tema sobre informação indo para o governo ou a Receita."},
        "tetos": {"gerar_pautas": 3, "video_opus": 3},
        "tarefas": [
            _t("pautas", "gerar_pautas", 3, dias="1-7", horarios=["06:10"], marcas={"core-pt": 3}),
            _t("video", "video_opus", 3, dias="1-7", horarios=["08:30"], marcas={"core-pt": 3},
               regra="a produção do vídeo depende da fábrica, que não está neste servidor"),
        ],
        "metas": [_m("posts", 3, "max", origem="fábrica brands/core-pt: posts_por_dia_max 3")],
    },
]

POR_ID = {a["id"]: a for a in ATUACOES}


def do_workspace(slug: str) -> list[dict]:
    return [a for a in ATUACOES if a["workspace"] == slug]
