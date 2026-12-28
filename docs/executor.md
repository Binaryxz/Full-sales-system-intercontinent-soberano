# Executor: heartbeat, metas, planos e aprendizado

**Quem faz o quê**
- **Binary plat** executa: escreve rascunhos de resposta e follow-up, pautas e legendas, e o relatório do dia. Usa o banco de aprendizado da atuação no prompt e na coleção RAG (`bx-<workspace>-<atuação>`). Só `chat/completions` e RAG; `/v1/agente` não é usado porque liga carteira e navegador por padrão.
- **Plataforma** mede (scanner + relatos), atualiza o aprendizado com as aberturas que convertem ou dão problema, monta a fila de ligações e enriquece a prospecção.
- **Agente legado** (agent_monitor, agent_monitor_core, Europa, Momentum, omnichannel, audit_ads) continua enviando até a outbox ser homologada. Ele relata o que fez em `POST /executor/leituras` e pega o que foi aprovado em `POST /executor/outbox/pegar`.
- **Sessão Claude (Opus)** lê `GET /executor/analise` com token de agente e propõe plano novo (`POST /executor/planos`) e aprendizados. Produz os vídeos (tarefas `video_opus`) e os conclui.
- **Humano** aprova planos e cada ação da outbox. A autonomia "aplicar dentro dos tetos" é opcional.

**Travas que não dependem de configuração**
- Integração `executor` em off por padrão. Em dry_run, só tarefas internas rodam; nada vai para a IA e nada entra na outbox.
- Kill switch do workspace, da integração `executor` ou da atuação (`exec:<id>`) para tudo na hora.
- Quantidade acima do teto, tipo desconhecido ou vídeo fora do Opus: o plano é recusado.
- Texto com promessa falsa ("vimos seu interesse", "você pediu"…) é descartado, mesmo editado na aprovação.
- Telefone e e-mail são mascarados antes de qualquer modelo. O pacote de análise não leva conversas.
- Tokens de agente: `bxa_…`, mostrados uma vez, só o hash guardado, um workspace, 1 a 365 dias, revogáveis.

**Heartbeat**: `BX_EXECUTOR_HEARTBEAT=true` liga o laço (cada `BX_EXECUTOR_TICK_S`). Um lock no Postgres garante uma instância executando; slot único por tarefa e horário evita duplicar.

**Treino**: `GET /executor/dataset.jsonl?atuacao=` exporta os pares aprovados e enviados, mais as aberturas vencedoras, sem contato. Esse arquivo vai para a Forja (Polímata `treinar_na_forja`).
