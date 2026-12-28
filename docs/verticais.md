# Verticais

Cada vertical (Fintech OS, Agro OS, Retail OS, AI OS na Binary; Core na Core) é um universo próprio, com:

| Aba | O que tem |
|---|---|
| Produto e ICP | texto do produto (do binaryxz.com) e ICP, editáveis; atuações do executor, caixas do Chatwoot, marcas de conteúdo e produto do radar ligados à vertical |
| Métricas | totais de 7/30/90 dias, série diária e placar das atuações. A fonte é o histórico importado mais o que o executor mede |
| Metas | metas configuráveis (métrica, alvo, mín./máx., período), com realizado e status. A chave interna é `vertical:<code>` |
| Aprendizados | relatório por **versão de mensagem** com taxa de resposta, positiva, conversão e SAIR, mais o Δ em p.p. sobre a versão anterior; aprendizados com a taxa da versão como evidência |
| Mensagens e logs | o que o executor gerou (outbox), execuções e eventos de auditoria da vertical |
| Chats | conversas importadas e conversas do Chatwoot das caixas ligadas. Com o token, o Chatwoot é lido ao vivo; há link para abrir no Chatwoot |
| Radar | concorrentes do produto da vertical; adicionar e remover (remover arquiva) |
| Conteúdo | posts da fábrica por marca e pautas aguardando aprovação |
| Rotina | rotina em texto, versionada (reescrever cria uma nova versão), e as tarefas do executor de cada atuação, editáveis |
| IA | orquestradora, IAs da vertical (SDR, conteúdo, analista, orquestradora e outras que você criar) e o diário de instruções do Opus |
| Importar histórico | upload das conversas e planilhas |

Não existe mais Wati: o seed apaga a integração e as rotinas falam de WhatsApp Cloud via Chatwoot.

## Importar o histórico

O upload vai para `POST /api/w/{ws}/verticais/{code}/importar` (multipart) com os campos `arquivos[]`, `meus_nomes` e `formato_data`. Faça uma importação por vertical. São até 300 MB por envio.

Formatos aceitos:

- **WhatsApp exportado** (`.txt`, ou `.zip` com `_chat.txt`), de Android ou iPhone. "Seus nomes" diz quais remetentes são o time.
- **Planilha** (`.csv`/`.xlsx`) de mensagens, com colunas data, conversa/contato, direção e texto.
- **Planilha** de totais por dia, com data, disparos, respostas, reuniões, etc. Sinônimos de colunas são aceitos.
- **JSON** do Chatwoot (conversas com `messages`) ou do scanner.
- **Diário de experimentos** (`.md`, um dia por arquivo): as linhas `- enviados: 75` viram totais do dia. As tabelas são ignoradas.
- **Placar A/B** (`.json`, `{"<segmento>": [{"id", "env", "pos", "neg", "txt", "ativo"}]}`): cada variante vira uma versão da
  etapa `abertura_<segmento>`. O placar novo substitui o anterior.
- **`.zip`** com qualquer combinação dos formatos acima.

Ao gravar, telefones e e-mails são mascarados. Reimportar atualiza a conversa (pela chave), sem duplicar. Cada importação refaz:

- **Versões.** O mesmo texto vira uma versão (nome, número e link ignorados) a partir de 3 usos. As versões são numeradas pela data do primeiro uso, por etapa (abertura, follow-up, primeira resposta).
- **Taxas** por versão e **métricas diárias**.
- **Aprendizados**, a partir de 20 envios:
  - *vencedora*: resposta ≥ máx(5%, 1,25 × média);
  - *fraca*: resposta ≤ 0,5 × média, ou SAIR ≥ 5%;
  - *proibida*: textos vetados;
  - melhor e pior horário.

Os dados das conversas ficam só no Postgres; nada disso vai para o repositório.

## Orquestradora

`POST /verticais/{code}/orquestrar` com `{prompt, alvo: abliterated|polimata, pipeline_id?}`:

- **abliterated**: Binary plat (`chat`). Recebe a leitura completa da vertical (`GET /verticais/{code}/contexto`, sem dados pessoais) e o prompt da IA orquestradora.
- **polimata**: chama `conversar` no Polímata pelo `guard` do MCP.

A resposta é um JSON com **ações**: meta, aprendizado, rotina, ia_prompt, mensagem_teste, plano, radar_adicionar/remover, treinar e polimata.

- Cada ação é validada: permissão do papel, tetos de quantidade, textos proibidos e isolamento da Core.
- Nada muda até `POST /orquestracoes/{id}/aplicar`.
- Treinar manda para a Forja do Polímata as versões vencedoras. Na Core, o treino só roda com `core_training_authorized`.
- O motor `opus` só é aceito para vídeo.

Cada IA tem prompt versionado. As ações disponíveis:

- salvar versão;
- restaurar uma versão anterior;
- publicar na Binary plat (`/v1/prompts`);
- treinar na Forja.

O SDR do executor usa o prompt ativo do papel `sdr` da vertical.

## IA que lê o que você pede ao Opus

A sessão Claude (Opus) registra cada pedido do dono que toca uma vertical:

```
POST /api/w/{ws}/instrucoes
Authorization: Bearer bxa_...   (token de agente com executor.propose)
{"texto": "...", "vertical": "fintech"}   # vertical omitida = todas
```

A instrução fica `pendente`. Com o executor em `on`, o heartbeat entrega cada pendente à orquestradora:

- com `autonomia_claude = aplicar`, as ações de baixo risco (aprendizado, rotina, prompt de IA, mensagem em teste, plano) são aplicadas;
- o resto fica proposto para o dono aplicar na aba IA.

Se a orquestradora falhar, a instrução vira `falhou` e não é tentada de novo a cada heartbeat; reprocesse-a na tela. As regras de base do dono vêm do seed como `registrada`.

Requisitos para funcionar em produção:

- chave da Binary plat no cofre do servidor;
- URL e token do Polímata configurados;
- executor ligado (`on`). O padrão é `off`.

## Pacote de conhecimento

O que os handoffs das operações ensinam é conteúdo interno: produto, preços, contrato, placares e regras. Como o repositório
é público, esse conteúdo não fica no código. O dono aplica um pacote JSON em **Verticais > Aplicar pacote de conhecimento**
(`POST /api/w/{ws}/verticais/pacote`, permissão `executor.write`).

- O formato está descrito em `bx/verticais/handoffs.py`.
- O pacote só toca as verticais do workspace aberto; vertical de outro workspace é ignorada.
- Produto e ICP só são trocados enquanto o dono não editou a vertical na tela.
- Reaplicar o mesmo pacote não duplica nada.
