"""Catálogo das rotinas de cada agente, detalhe por detalhe, tirado dos repositórios de origem.

Cada rotina diz: quem roda, quando (fuso de São Paulo, salvo indicação), os passos na ordem, as travas que param
tudo, o que é medido, as regras do dono, o que já deu certo e errado, e o estado na plataforma unificada
(`portado`, `parcial`, `so_leitura`, `pendente`). Texto de playbook não muda comportamento sozinho: aqui fica o
registro versionado; a execução segue as políticas da plataforma.
"""
from __future__ import annotations

VERSAO = "2026-12-27"

ROTINAS: list[dict] = [
    # ------------------------------------------------------------------ CORE
    {
        "id": "core_disparo_manha", "workspace": "core", "agente": "Core · outbound WhatsApp (escritórios)",
        "origem": "agent_monitor_core: ops/PLAYBOOK.md, ops/APRENDIZADOS.md, ops/chatwoot_ops.py, ops/wati_ops.py",
        "canal": "WhatsApp Cloud · Chatwoot conta 9, caixa 112 \"Core BR - Disparos\"",
        "quando": "Seg–sex ~9h45 (disparo perto das 10h). Sábado e domingo: nada sai (trava `fim_de_semana()`).",
        "passos": [
            "Reler APRENDIZADOS.md e o placar do experimento ativo (`experimento`).",
            "`saude`: leitura, sem-WhatsApp (131026), spam (131048/131049), qualidade do número; diz quantos disparar "
            "(sobe um degrau com spam < 5%, corta à metade entre 5% e 15%, pausa > 15%).",
            "`pendentes --horas 72`: responder cada conversa. Janela aberta → texto; fechada → template (`fup_caso`) "
            "se o lead ainda não recebeu template hoje. Gravar etapa (`core_etapa`, `core_data`).",
            "`fups --enviar --max 300`: interessados e cadastro primeiro, depois quem não respondeu, depois reenvio. "
            "Máx. 2 follow-ups por lead.",
            "`fila N` + `disparar`: só advocacia e contabilidade, 2 de advocacia para 1 de contabilidade, nunca quem "
            "já tem conversa; atribuição de template alternada dentro de cada público (estratificada).",
            "Reposição da base: < 5.000 na fila → `importar CSV 5000` do motor de CNPJ (escritórios recém-abertos).",
            "Resumo: lidos estimados de ontem vs meta de 700, disparados, follow-ups, respondidos, interessados, SAIR, "
            "casos para o responsável comercial.",
        ],
        "travas": [
            "Arquivo `ops/PAUSA`: nenhum disparo/follow-up (respostas continuam).",
            "Bloqueio de quem estava no Wati: sem `bloqueio CSV`, `fila`/`disparar` recusam.",
            "Qualidade fora de GREEN para o disparo (exceção registrada `CORE_ACEITA_RED=1`, decisão do usuário).",
            "Trava em tempo real: para se ≥ 20% dos recentes bloqueados, ou erro locked/restrict/banned/disabled.",
            "Teto diário = tier da Meta (`CORE_TIER`) somando disparos e follow-ups; número novo sobe 100 → 250 → 500 "
            "→ 700, nunca mais de um degrau por dia.",
            "Lotes de 25 a cada 15 s. `envio_ok` reconhece `success:false` (sem crédito) como erro.",
            "Todo envio leva \"(se não quiser receber mais, responda SAIR)\"; SAIR suprimido na hora.",
        ],
        "metricas": ["entregues", "lidos (34–40% em 24 h)", "resposta de pessoa", "SAIR", "reclamação real",
                     "interessados", "PDF enviado", "cadastro de escritório no banco (account_products kind=escritorio)"],
        "regras_dono": [
            "1º toque só UTILITY aprovado; campeão `util_verif_v01_contato` (confirmação de contato).",
            "Nunca dizer que a pessoa se cadastrou, pediu contato ou demonstrou interesse.",
            "Falar só o que está na apresentação institucional (knowledge/core.md).",
            "Link de parceiro é corebr.io/escritorios/cadastro (o /auth/cadastro cria conta de empresa).",
            "PDF e convite de parceria só para escritórios; cliente final vai para abertura/diagnóstico.",
        ],
        "funcionou": [
            "Templates honestos: confirmação de contato 6,8% de \"Sim\" vs pitch 2,0% (E2, z≈2,4); resposta humana "
            "C≈20% · B≈11% · A≈4%; 0% de spam com lotes intercalados.",
            "Número novo GREEN no 1º lote de 100: 95% entregues, 40% lidos em 5 h.",
            "Respostas padrão automáticas (SIM → apresentação; Manda → PDF) respondendo em minutos.",
        ],
        "falhou": [
            "\"Vimos seu interesse…\" em contato frio: reclamações, 131048 em 55–57% (10/11) e conta travada (12/11).",
            "Subir de 100 para 950 no 1º dia do número novo → qualidade RED (07/12).",
            "Wati com cota 429 parou a operação 2 dias; `success:false` marcou 1.143 como enviados.",
            "Link de cadastro errado desde o início: zero cadastros de escritório até 16/12.",
            "Outro remetente humano usando a caixa 112 com o texto proibido, somando volume ao número RED.",
        ],
        "plataforma": {"estado": "parcial", "onde": "Rotina diária (leitura), motor de experimentos, guardrails, rampa "
                       "(bx/routines/volume.py), scanner (caixa 112). Envio real: fase 2 (outbox + aprovação)."},
    },
    {
        "id": "core_respostas_hora", "workspace": "core", "agente": "Core · respostas de hora em hora",
        "origem": "agent_monitor_core: ops/PLAYBOOK.md (rodadas 10h13–19h13)",
        "canal": "Chatwoot conta 9, caixa 112", "quando": "Seg–sex, de hora em hora, 10h13 às 19h13.",
        "passos": ["`pendentes --horas 3`", "Responder (regras de conversa) e marcar etapa", "Sem disparo e sem follow-up."],
        "travas": ["Meta validada: responder escritório em < 1 h.", "Remuneração/parceria = lead quente → `transferido` "
                   "para o responsável comercial."],
        "metricas": ["tempo até a 1ª resposta", "pendentes"],
        "regras_dono": ["Etapas: disparado → fup_disparo1 → fup2; interessado/cadastro_enviado → fup1 → fup2; "
                        "sem_interesse/nao_contatar = nunca mais."],
        "funcionou": ["Resposta em minutos aos \"Sim\"."], "falhou": ["Respostas só 3×/dia deixaram lead quente 2 h esperando."],
        "plataforma": {"estado": "so_leitura", "onde": "Scanner: conversas com pessoa esperando resposta e 1ª resposta "
                       "mediana por caixa."},
    },
    {
        "id": "core_experimentos", "workspace": "core", "agente": "Core · ciclo diário de experimentos e templates",
        "origem": "agent_monitor_core: ops/PLAYBOOK.md (ciclo de templates e de experimentos), ops/experimentos.json",
        "canal": "Meta (templates) + WhatsApp", "quando": "Toda manhã, antes do disparo.",
        "passos": [
            "`revisar`: template reclassificado para MARKETING ou rejeitado → apagar (só os nossos), pesquisar formatos "
            "aprovados, recriar versionado (`_v02`).",
            "Decidir o experimento: braço com reclamação ≥ 2% morre; n atingido → |z| ≥ 1,96 promove; senão empate.",
            "Abrir o próximo só com evidência A/B (REFERENCIAS.md); uma variável por teste.",
            "Uma frente de aprendizado por dia; registrar o que vi → o que concluí → o que fiz.",
        ],
        "travas": ["Nunca declarar vencedor antes do n.", "Reclamação real (ofensa/denúncia) separada de SAIR."],
        "metricas": ["placar por braço", "z contra controle", "n necessário"],
        "regras_dono": ["Verba de teste só utility (11/11)."],
        "funcionou": ["4 reclassificações até aprovar `util_optin_v03_preferencia` e `util_verif_v01_contato` como UTILITY.",
                      "`util_verif_v02_responsavel` aprovado (14/11): o que reclassifica é a apresentação, não a pergunta."],
        "falhou": ["Qualquer 1º toque frio com origem + permissão virou MARKETING (4 de 4)."],
        "plataforma": {"estado": "portado", "onde": "bx/experiments (alocador corrigido, guardrails, estatística); "
                       "Experimentos e Rotinas no painel."},
    },
    # ------------------------------------------------------------------ BINARY BR
    {
        "id": "binary_manha_sdr", "workspace": "binary", "agente": "Binary BR · SDR WhatsApp (meta 3 agendamentos/dia)",
        "origem": "agent_monitor: operacao/PLAYBOOK.md, operacao/APRENDIZADOS.md, operacao/CLAUDE.md, scripts/*",
        "canal": "WhatsApp Cloud (Meta) via Chatwoot conta 2 (caixas 59 new, 58 newsales, 66 NovoSales, 107 NewSales3, 105 Aline). Wati desativado em dez/2026: passos e números abaixo com Wati são histórico.",
        "quando": "Dias úteis 9h37 (rodada da manhã); sem disparo em feriado.",
        "passos": [
            "Medir entrega do disparo de ontem (amostra de 60 por broadcast); FAILED > 20% → sem leads novos hoje.",
            "Sincronizar a caixa new e as caixas de disparo no Chatwoot (antes: `sync_wati_recent.py`).",
            "Responder tudo que chegou (roteiro da Aline).",
            "Follow-up: quem recebeu `disparo_utility23` há 2+ dias, leu e não respondeu → `utility_2_both_2` "
            "com o E1 da Aline. `fup_1` (marketing) proibido.",
            "Follow-up caixa new (`fup_scan_new.py`): só com OK do closer (check-box), 1 a cada 7 dias.",
            "Disparo novo (A/B só utility): `ab.py avaliar` → montar ~400 → `enviar2.py` em lotes de 50 → registrar.",
            "Relatório: enviados, respostas, horários oferecidos, quem escolheu horário, placar vs meta 3.",
        ],
        "travas": ["HTTP 429 = cota do mês esgotada (volta dia 1º).", "`success:false` = sem crédito: parar e avisar.",
                   "Nunca repetir telefone+modelo (`envios.jsonl`).", "Entrega caindo (FAILED/restricted) → parar."],
        "metricas": ["placar (lead escolheu horário)", "resposta humana em 3 dias", "undeliverable"],
        "regras_dono": [
            "Roteiro da Aline na ordem: E1 solução → E2 confirmação + E3 prazo → E4 preço (Fintech OS a partir de "
            "R$ 30 mil; gateway R$ 17 mil; Tech Ops R$ 6 mil / R$ 14 mil) + E5 dois horários → E6 avisar o closer.",
            "Nunca confirmar reunião; nunca passar por cima da Aline (5 dias); continuar onde o lead parou.",
            "Lista de não-follow-up (nao_fup.txt), recusas, perto_de_fechar, clientes em negociação específica.",
        ],
        "funcionou": ["Utility curto no 1º contato: 19,9–20,8% de resposta humana em 3 dias (outubro).",
                      "Dois horários já na mensagem: 9,3% escolheram horário.",
                      "Caixa new e leads de formulário convertem muito mais que o Wati frio."],
        "falhou": ["Pitch longo no parâmetro: 1,8% útil e 0 reuniões em 1.430 envios; 33–47% undeliverable.",
                   "Marketing (fup_1): ~91% do gasto, quase nenhuma reunião, 57% bloqueados.",
                   "Oferta por canal novo para lead antigo (Binary Start): 0 reuniões em 495, respostas \"golpe\"."],
        "conflito": "Os textos campeões da Binary (\"Vimos seu interesse em .\" / \"Recebemos sua solicitação…\") são "
                    "exatamente os que a Core aprendeu a nunca usar em contato frio (reclamação, RED, conta travada) e "
                    "que o prompt mestre proíbe (R4: persona/afirmação falsa). Decisão de governança pendente.",
        "plataforma": {"estado": "parcial", "onde": "Plays (leitura), experimentos, scanner (caixas da conta 2). "
                       "Agendamento (suggest_time) e envio: pendentes."},
    },
    {
        "id": "binary_respostas_2h", "workspace": "binary", "agente": "Binary BR · rodadas de resposta",
        "origem": "agent_monitor: operacao/PLAYBOOK.md, scripts/rodada.py, rodada_cw.py, resp_chatwoot.py",
        "canal": "Chatwoot (66, 107, 58); Wati desativado", "quando": "Dias úteis, de hora em hora 9h–18h (CLAUDE.md) / a cada 2 h (PLAYBOOK).",
        "passos": ["`rodada.py` e `rodada_cw.py`", "Responder pelo roteiro (uma etapa por mensagem)",
                   "Lead escolheu horário → placar + aviso ao closer", "Recusa → agradecer uma vez e marcar."],
        "travas": ["Aline escreveu nos últimos 5 dias → não entrar.", "Etiquetas perdido*/cliente/fup_desligado → não enviar.",
                   "Fora da janela de 24 h só modelo (NovoSales: service_status_update; NewSales3: nenhum utility)."],
        "metricas": ["leads esperando 20+ min"], "regras_dono": ["Só o canal de disparo conta no placar (era o Wati até dez/2026)."],
        "funcionou": ["Responder rápido."], "falhou": ["Responder por cima da Aline; pular etapas para agendar mais rápido."],
        "plataforma": {"estado": "so_leitura", "onde": "Scanner (pendências por caixa e histórico)."},
    },
    {
        "id": "binary_antigolpe", "workspace": "binary", "agente": "Binary Start · recuperação \"não é golpe\"",
        "origem": "agent_monitor: operacao/PLAYBOOK.md (28/11), enviar_antigolpe.py, medir_antigolpe.py",
        "canal": "Chatwoot caixas 59/58 (e 66 se vencer)", "quando": "Medição em toda rodada da manhã.",
        "passos": ["A/B do final: S1 \"Ainda faz sentido para você?\" × S2 \"Quer que eu faça uma simulação…\"",
                   "Resposta ≥ 5% → expandir para as 248 da NovoSales em lotes de 50 com nova mini variação."],
        "travas": ["Envio em massa para conversas antigas só com confirmação explícita do closer."],
        "metricas": ["resposta por braço"], "regras_dono": ["Duplicar o que dá certo com mini variações e medir."],
        "funcionou": [], "falhou": [],
        "plataforma": {"estado": "pendente", "onde": "Campanha + aprovação (fase 2)."},
    },
    # ------------------------------------------------------------------ EUROPA
    {
        "id": "europa_dispatch", "workspace": "binary", "agente": "Prospecção Europa · dispatch consent-first",
        "origem": "agentic_prospeccao_europa: README §4–5, src/prospeccao/dispatcher.py, consent.py, experiments.py, icp.py",
        "canal": "WhatsApp +353 (Chatwoot conta 8, caixa 101) + Twenty CRM + e-mail",
        "quando": "Loop a cada 5 min; dias úteis, horário comercial local; ≥ 6 s entre envios.",
        "passos": [
            "Fontes: Companies House, FCA register, CRO Ireland, OpenCorporates, CSV → ICP (fintech, até ~£10M; "
            "vertical e faixa de porte explicáveis).",
            "Convite (1º toque) por e-mail + LinkedIn no UK/IE (só Ltd/LLP); só LinkedIn/eventos na DE; aviso Art. 14, "
            "link wa.me e opt-out.",
            "WhatsApp só depois do opt-in (formulário ou mensagem do lead).",
            "Intro A/B (Thompson, 20% exploração) → follow-ups D+2, D+5, D+10; \"later\" = nutrição 90 dias.",
            "1ª resposta do lead → tarefa no Twenty com prazo de 2 h.",
            "`improve` 1×/dia: diário em research/journal + indicadores no Twenty.",
        ],
        "travas": ["Teto = min(400, tier × 0,8) − enviados em 24 h (sem chaves Meta assume TIER_250 → 200).",
                   "Pausa se qualidade YELLOW/RED.", "Gate de consentimento: opt-in ativo, fora da supressão, < 365 dias.",
                   "Guardrails: opt-out > 3%, bloqueio > 1%, 131049 > 5% pausam a variante.",
                   "Todas as variantes pausadas → nenhum envio (bug corrigido; regressão na plataforma)."],
        "metricas": ["reunião agendada (primária)", "resposta qualificada = 0,3 reunião", "opt-out", "bloqueio"],
        "regras_dono": ["UTILITY só para transacional verdadeiro; nada de \"você pediu\"."],
        "funcionou": ["Continuação de conversa real: 35% de resposta (lição do Wati)."],
        "falhou": ["Lista fria: 90% de falha e 56% de bloqueio 131049.",
                   "Diário 23/11: 120 envios, 5 respostas, 3 opt-outs, 0 reuniões; número em TIER_250."],
        "plataforma": {"estado": "parcial", "onde": "Alocador/guardrails/estatística portados com o bug corrigido; "
                       "consentimento e supressão no modelo canônico; envio: fase 2."},
    },
    # ------------------------------------------------------------------ MOMENTUM
    {
        "id": "momentum_play", "workspace": "binary", "agente": "Momentum · social selling Instagram + SDR",
        "origem": "momentum: README (Play, SDR, LGPD), src/pipeline/*, src/play/*",
        "canal": "Instagram (Apify + API oficial) + Chatwoot (Agent Bot \"SDR Momentum\")",
        "quando": "Play 1×/dia em `schedule.pipelineHour`; envio da fila a cada 5 s respeitando limite por hora; "
                  "limpeza LGPD semanal; retentativa de webhooks.",
        "passos": ["Coletar comentários nos perfis concorrentes (Apify) e no perfil próprio (bônus).",
                   "Pontuar (intenção por palavras-chave, perfil, recência) e montar a fila diária humana.",
                   "SDR de IA no Chatwoot: responde, qualifica, manda agenda; preço/contrato/reclamação → nota interna e handoff.",
                   "Play guarda funil antes/depois e log de cada passo; um passo que falha não para os outros."],
        "travas": ["Só um play por vez.", "DM só dentro da janela de 24 h / API oficial.",
                   "Time respondeu → IA sai da conversa.", "Opt-out apaga e guarda só hash do username."],
        "metricas": ["leads, qualificados, fila, mensagens IA, enviadas, respostas, reuniões", "custo Apify por execução"],
        "regras_dono": ["Base legal: legítimo interesse com avaliação guardada; retenção `retentionDays`."],
        "funcionou": ["Play com histórico passo a passo (modelo para a plataforma)."],
        "falhou": ["Actors do Apify mudam de formato; curtidas são sinal fraco."],
        "plataforma": {"estado": "parcial", "onde": "Motor de Play portado (bx/plays/engine.py); Momentum segue worker TS."},
    },
    # ------------------------------------------------------------------ VOZ
    {
        "id": "voz_rodada", "workspace": "binary", "agente": "Omnichannel · ligações com IA (Aline)",
        "origem": "omnichannel_integrated: docs/OPERACAO.md, docs/ESTADO.md, src/omnichannel/*",
        "canal": "WhatsApp Calling API (Meta) + ElevenLabs; gatilho por etiqueta no Chatwoot (contas 2 e 8)",
        "quando": "Rodada de hora em hora, dias úteis, 10h–18h; fora do horário agenda para o próximo útil.",
        "passos": [
            "Conversa recebe etiqueta `ligar` (Europa: `ligar` + `call-ok` quando o lead aceita a ligação com IA).",
            "Consultar permissão de chamada na Meta; sem ela, enviar modelo de permissão pela conversa e esperar "
            "(confere a cada 10 min; desiste em 7 dias, sem gastar tentativa).",
            "Ligar (WebRTC/aiortc) e ponte de áudio com o agente da ElevenLabs (PCM 16 kHz); fim por desligar, "
            "end_call, 60 s sem atender ou 20 min.",
            "Pós-ligação (webhook HMAC): resumo, dados e transcrição como nota no Chatwoot; etiquetas "
            "`ligacao-em-andamento` / `-sem-resposta` / `-falhou`; atributos `ligacao_*`.",
        ],
        "travas": ["`CALL_MODE` dry-run/on.", "`CALL_ONLY_PHONES` (trava de teste) e `CALL_TEST_ANY_HOUR` — tirar antes "
                   "de liberar para leads.", "`nao-ligar` honrado na hora; agente se identifica como IA.",
                   "Webhooks assinados (Meta por app, ElevenLabs HMAC, Chatwoot por token)."],
        "metricas": ["tentativas", "atendidas", "duração", "resultado/resumo"],
        "regras_dono": ["Não mexer nos webhooks dos apps Newsales3, sales2, Chatwoot, Evolution, nem no stack `wacalls`."],
        "funcionou": ["07/12: primeira ligação real (65 s, resumo recebido); voz v3 Conversational, estabilidade 0.65."],
        "falhou": ["Integração WhatsApp da ElevenLabs: erro 138038.",
                   "Europa: Calling API exige limite ≥ 2.000 (o +353 está em 250).",
                   "httpx logava a URL com access_token (corrigido)."],
        "plataforma": {"estado": "so_leitura", "onde": "Scanner: etiquetas/atributos de ligação e estado de chamada "
                       "de cada número na Meta; saúde do conector."},
    },
    # ------------------------------------------------------------------ AUDIT ADS
    {
        "id": "audit_ads", "workspace": "binary", "agente": "Agent Audit Ads · auditoria de tráfego pago",
        "origem": "agent_audit_ads: README, ads_audit/*",
        "canal": "Meta/Google Ads + Chatwoot (código de rastreio [COD:A07]) + histórico do gerenciador",
        "quando": "Sob demanda (`report` sem IA; `agent` com Claude). Concorrentes no Apify só com 28+ dias desde a última.",
        "passos": ["Sincronizar conversas (labels qualificado/venda/perdido_<motivo>, valor_venda).",
                   "Performance real × plataforma (custo por qualificado/venda do CRM, ROAS real, enganosas/subestimadas).",
                   "Realocação de verba simulada; melhores horários (bayesiano); comportamento nas conversas.",
                   "Auditoria do gestor (diferença-em-diferenças); fadiga, saturação, anomalias, concentração."],
        "travas": ["Read-only por padrão.", "Atribuição < 80% é o primeiro problema."],
        "metricas": ["taxa de atribuição", "custo por qualificado", "ROAS real"],
        "regras_dono": [], "funcionou": ["Demo identifica todos os padrões plantados."], "falhou": [],
        "plataforma": {"estado": "parcial", "onde": "Lista de concorrentes migrou para o Radar; relatório: worker."},
    },
    # ------------------------------------------------------------------ PROSPECÇÃO BR
    {
        "id": "prospeccao_br", "workspace": "binary", "agente": "Prospecção Brasil · base pública de CNPJ (fintechs)",
        "origem": "docs: prospeccao-fintech/guia.mdx e scripts/* (filtro_cnae.sql, socios_decisor.sql, "
                  "filtrar_cnpjs_local.py, validar_telefone.py, enrich_leads_gratis.py, agentic_enrich.py, "
                  "filtrar_porte_empresa.py, adaptar_formato_importacao.py)",
        "canal": "Receita Federal (dados abertos) → CRM", "quando": "Mensal (snapshot da Receita) + enriquecimento em lotes.",
        "passos": ["Filtro: 13 CNAEs com peso (total 23), limiar 35%, OU palavra-chave fintech; ativo; capital ≤ R$ 5 mi.",
                   "Decisor provável: sócio administrador (qualificações 05/10/16/49/65), senão o mais antigo.",
                   "Validação de telefone (libphonenumber; 9º dígito; placeholder).",
                   "Enriquecimento com fonte: site, telefone/WhatsApp comercial público, LinkedIn do decisor, porte.",
                   "Score explicável → aprovação humana → Conta/Pessoa no CRM; export no formato de importação."],
        "travas": ["Integração `prospect` em off/dry_run/on; kill switch.", "Supressão por hash antes de tudo.",
                   "Sem CPF armazenado; sem data broker (Sherlocker) e sem checagem não oficial de WhatsApp (Baileys)."],
        "metricas": ["leads por estágio", "telefones válidos", "suprimidos", "aprovados"],
        "regras_dono": [], "funcionou": [], "falhou": [],
        "plataforma": {"estado": "portado", "onde": "Página Prospecção BR (bx/prospect)."},
    },
    {
        "id": "prospeccao_agro", "workspace": "binary", "agente": "Prospecção Agro OS · base pública de CNPJ (agronegócio)",
        "origem": "mesma esteira da prospeccao_br (docs: prospeccao-fintech) com o perfil do setor em bx/prospect/perfis.py",
        "canal": "Receita Federal (dados abertos) → CRM", "quando": "Mensal (snapshot da Receita) + enriquecimento diário 08:20.",
        "passos": ["Filtro: 18 CNAEs do agro com peso (atacado de grãos/soja/café/algodão, insumos e defensivos, máquinas, "
                   "armazéns gerais, serviços de colheita, FIAGRO/CRA, agtechs); CNAE principal pesa em dobro; limiar 12% "
                   "OU palavra-chave do agro; capital ≥ R$ 250 mil para entrar (pontua a partir de R$ 500 mil).",
                   "Decisor: sócio administrador; em cooperativa, presidente/diretor; alvo é crédito/financeiro.",
                   "Score do setor: +12 cooperativa, +8 FIAGRO, +6 armazém/cerealista; 5 a 60 anos de atividade.",
                   "Enriquecimento com fonte: site, telefone comercial, LinkedIn do decisor, porte (até 2.000 funcionários).",
                   "Aprovação humana → Conta/Pessoa no CRM. Abordagem pelo SDR da vertical Agro com as regras abaixo."],
        "travas": ["Integração `prospect` em off/dry_run/on; kill switch.", "Supressão por hash antes de tudo.",
                   "Sem CPF armazenado.", "Só Brasil: CPR e tokenização não são abertura padrão fora do país."],
        "metricas": ["leads por estágio (vertical agro)", "aprovados", "reuniões/semana"],
        "regras_dono": ["Agro: falar de crédito rural, CPR digital, lastro/garantia e dados de lavoura; nunca vender 'banco'.",
                        "Agro: não abordar na semana de pico de plantio ou colheita da região; melhor janela é entressafra e funding.",
                        "Agro: cooperativa decide em conselho; pedir reunião com o gerente e mandar material para o conselho."],
        "funcionou": [], "falhou": [],
        "plataforma": {"estado": "portado", "onde": "Prospecção BR com vertical = agro (bx/prospect/perfis.py)."},
    },
    {
        "id": "prospeccao_retail", "workspace": "binary", "agente": "Prospecção Retail OS · base pública de CNPJ (varejo e parceiros)",
        "origem": "mesma esteira da prospeccao_br (docs: prospeccao-fintech) com o perfil do setor em bx/prospect/perfis.py",
        "canal": "Receita Federal (dados abertos) → CRM", "quando": "Mensal (snapshot da Receita) + enriquecimento diário 08:25.",
        "passos": ["Filtro: 18 CNAEs do varejo (departamentos, vestuário, calçados, cosméticos, móveis, eletro, bebidas...) e de "
                   "integradores/agências de e-commerce; CNAE principal pesa em dobro; limiar 10% OU palavra-chave (loja, "
                   "e-commerce, marketplace, VTEX, Shopify, Nuvemshop); capital de R$ 50 mil a R$ 20 mi.",
                   "Score do setor: +10 integrador, +8 e-commerce/marketplace, +6 omnichannel e plataformas; −10 sem site.",
                   "Enriquecimento com fonte: site/loja online, marketplace, telefone comercial, decisor, porte (até 500).",
                   "Aprovação humana → Conta/Pessoa no CRM. Agência/integrador vai para parceria; varejista para venda."],
        "travas": ["Integração `prospect` em off/dry_run/on; kill switch.", "Supressão por hash antes de tudo.", "Sem CPF armazenado."],
        "metricas": ["leads por estágio (vertical retail)", "parceiros novos/mês", "aprovados"],
        "regras_dono": ["Retail: parceiros primeiro; agência e integrador recebem proposta de parceria, não de venda.",
                        "Retail: varejista sem canal digital ativo é descartado.",
                        "Retail: evitar abordagem em Black Friday, Natal e Dia das Mães; melhor janela é o mês seguinte."],
        "funcionou": [], "falhou": [],
        "plataforma": {"estado": "portado", "onde": "Prospecção BR com vertical = retail (bx/prospect/perfis.py)."},
    },
    {
        "id": "core_motor_cnpj", "workspace": "core", "agente": "Core · motor de lista (escritórios recém-abertos)",
        "origem": "agent_monitor_core: ops/PLAYBOOK.md (reposição) → `prospeccao-core/gerar_lista_core.py` do repo docs",
        "canal": "Receita Federal", "quando": "Quando a fila tem < 5.000; ~35 min.",
        "passos": ["Gerar leads_core.csv com a base mensal mais recente (advocacia e contabilidade abertas após a data de corte).",
                   "Excluir celular que aparece em escritório dos mesmos CNAEs aberto antes."],
        "travas": ["CSV com dado pessoal só no scratchpad, nunca no Git."],
        "metricas": ["base restante"], "regras_dono": [], "funcionou": [],
        "falhou": ["A pasta prospeccao-core NÃO existe no repo docs clonado: só prospeccao-fintech. O gerador da Core "
                   "precisa ser recuperado ou reescrito (mesmo motor, CNAEs 6911-7/01 e 6920-6/01)."],
        "plataforma": {"estado": "pendente", "onde": "Reusar bx/prospect com ICP da Core (CNAEs jurídicos/contábeis)."},
    },
    # ------------------------------------------------------------------ PLATAFORMA
    {
        "id": "plataforma_radar", "workspace": "*", "agente": "Radar de concorrentes", "origem": "plataforma (bx/radar)",
        "canal": "sites, GDELT, RSS, Instagram Business Discovery", "quando": "Agendador a cada 60 s (BX_RADAR_SCHEDULER).",
        "passos": ["Coleta com SSRF-safe fetcher e robots", "Diff e resumo por IA (radar_ai)", "Gaps por peso × distância."],
        "travas": ["radar_ai off/dry_run/on", "kill switch"], "metricas": ["mudanças", "publicações"],
        "regras_dono": [], "funcionou": [], "falhou": [], "plataforma": {"estado": "portado", "onde": "Radar"},
    },
    {
        "id": "plataforma_social", "workspace": "*", "agente": "Social · fila de aprovação da fábrica de conteúdo",
        "origem": "deepfake: fabrica/ (memoria.md)", "canal": "Instagram/vídeos", "quando": "Contínuo",
        "passos": ["Ler fila da fábrica", "Aprovar/rejeitar com motivo (social.approve)"],
        "travas": ["Binary IG e vídeo de produto novo só com o \"aprovado\" explícito do dono."],
        "metricas": ["aguardando", "publicados"], "regras_dono": [], "funcionou": [], "falhou": [],
        "plataforma": {"estado": "portado", "onde": "Social"},
    },
]


# Prompt mestre × plataforma: o que foi pedido, o que existe e o que falta (estado honesto).
REQUISITOS: list[dict] = [
    {"area": "Fase 0", "item": "Baseline dos 6 repos (452 Python + 40/83 Node)", "estado": "feito",
     "evidencia": "Reexecutado em 27/12: core 178, monitor 165, europa 55, omnichannel 39, audit 18 = 455 Python; "
                  "Momentum 83/83 com Postgres efêmero (os 43 skipped agora rodam)."},
    {"area": "Fase 0", "item": "Bug de variantes pausadas (Europa)", "estado": "feito",
     "evidencia": "Corrigido no alocador da plataforma com teste de regressão; branch claude/fix-paused-variants no repo "
                  "de origem aguardando OK para push."},
    {"area": "Fase 0", "item": "Segredos fora do Git", "estado": "feito",
     "evidencia": "Varredura em HEAD e histórico dos 6 repos: nenhum token commitado. Pendentes de rotação: chave de IA "
                  "colada no chat, token Polímata, segredos listados no ESTADO do omnichannel, envs públicos no Flux."},
    {"area": "Fase 0", "item": "ADRs e regras divergentes como política versionada", "estado": "parcial",
     "evidencia": "reuse-map, riscos e baseline em docs/; ADRs formais e policy packs ainda não. Conflito Core × Binary "
                  "sobre \"Vimos seu interesse\" registrado no catálogo de rotinas."},
    {"area": "Fase 1", "item": "Login, RBAC, workspaces isolados, Postgres, modelo canônico", "estado": "feito",
     "evidencia": "Argon2, cookie HttpOnly, CSRF, 7 papéis, 404 entre workspaces, 4 migrações."},
    {"area": "Fase 1", "item": "Ingestão Chatwoot/Wati em homologação", "estado": "parcial",
     "evidencia": "Scanner somente leitura das 5 contas do Chatwoot (conversas, e-mail, disparos, ligação, Meta); "
                  "ingestão canônica contínua ainda não. Wati desativado (dez/2026): fora do escopo."},
    {"area": "Fase 1", "item": "Visão executiva e conta 360", "estado": "parcial",
     "evidencia": "Visão geral e Contas existem; pipeline/propostas/receita dependem do Twenty (não conectado)."},
    {"area": "Fase 2", "item": "Consentimento, supressão, outbox, idempotência, aprovações", "estado": "parcial",
     "evidencia": "Tabelas de consentimento/supressão e portão de política (bx/policy/gate.py); outbox, fila Redis e "
                  "fila de aprovações R3 ainda não."},
    {"area": "Fase 2", "item": "Kill switch e modos off/dry-run/allowlist/shadow/canary/on", "estado": "feito",
     "evidencia": "Por workspace e integração; padrão off."},
    {"area": "Fase 2", "item": "Play com histórico (before/after, skipped, logs)", "estado": "feito",
     "evidencia": "bx/plays/engine.py + página Plays."},
    {"area": "Fase 3", "item": "Core responder/handoff/debounce/takeover", "estado": "pendente",
     "evidencia": "Regras catalogadas; execução continua no agent_monitor_core."},
    {"area": "Fase 3", "item": "Prospecção Europa (fontes oficiais, ICP, convites)", "estado": "parcial",
     "evidencia": "Motor de experimentos portado; fontes e dispatcher seguem no repo de origem."},
    {"area": "Fase 3", "item": "Prospecção Brasil (CNPJ)", "estado": "feito",
     "evidencia": "bx/prospect: filtro, decisor, telefone, enriquecimento com fonte, score, aprovação → CRM."},
    {"area": "Fase 3", "item": "Momentum atrás de contrato", "estado": "pendente", "evidencia": "Worker TS separado."},
    {"area": "Fase 3", "item": "Voz", "estado": "so_leitura",
     "evidencia": "Conector no ar (mode on, binary_br e europa prontos); a plataforma lê etiquetas/estado. Portainer "
                  "recusa a credencial desta sessão (Invalid JWT)."},
    {"area": "Fase 3", "item": "Audit Ads", "estado": "parcial", "evidencia": "Concorrentes no Radar; relatório no worker."},
    {"area": "Canais", "item": "E-mail", "estado": "so_leitura",
     "evidencia": "Caixas de e-mail do Chatwoot (35 E-mail Vendas, 70 E-mail Adm) entram no scanner; envio: fase 2."},
    {"area": "Canais", "item": "Social e comunidades", "estado": "parcial",
     "evidencia": "Fila de aprovação da fábrica; comunidades ainda não."},
    {"area": "Fase 4", "item": "Planner/Analyst semanal com diff e aprovação", "estado": "pendente", "evidencia": ""},
    {"area": "Fase 5", "item": "Dataset/model registry, golden sets, treino offline", "estado": "parcial",
     "evidencia": "Fábrica de IAs (Polímata) somente leitura; catálogo de modelos importados com aprovação."},
    {"area": "Infra", "item": "Redis, MinIO, pgvector, observabilidade", "estado": "pendente",
     "evidencia": "Deploy atual no Flux com Postgres embutido (homologação)."},
    {"area": "Infra", "item": "i18n pt-BR / en-GB / de-DE", "estado": "feito", "evidencia": "web/src/i18n."},
]


def para_workspace(slug: str) -> list[dict]:
    return [r for r in ROTINAS if r["workspace"] in ("*", slug)]
