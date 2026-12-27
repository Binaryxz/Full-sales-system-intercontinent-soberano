# Prospecção BR, Scanner do Chatwoot e Rotinas

## Prospecção BR (porte de `Binaryxz/docs/prospeccao-fintech`)

Fluxo: base aberta da Receita → filtro de ICP → validação de telefone → supressão → score explicável → enriquecimento com fonte → aprovação humana → Conta + Pessoa no CRM → exportação no formato de importação dos disparos.

- **Filtro** (`bx/prospect/cnpj.py`): 13 CNAEs com peso (total 23), limiar 35% do peso **ou** palavra-chave de fintech na razão social/fantasia; só ativas; capital até R$ 5 mi (ajustável). Lê os ZIPs/CSVs oficiais em streaming (três passadas).
- **Decisor**: sócio com qualificação de administrador (05, 10, 16, 49, 65). O script original usava 22, que é "Sócio" sem poder de gestão.
- **Telefone** (`phone.py`): `phonenumbers`, acrescenta o 9º dígito de celular antigo, marca números de dígito repetido.
- **Enriquecimento** (`enrich.py`): até 4 buscas (porte no LinkedIn com parada antecipada, site oficial ignorando agregadores, telefone/WhatsApp público, LinkedIn do decisor). Cada dado guarda a URL de onde veio. O juiz de IA, quando ligado, só pode escolher URLs que vieram da busca.
- **Modo**: integração `prospect` começa `off`; `dry_run` só diz o que faria; `on` busca. Kill switch vale.
- **Fora, por compliance**: consulta de CPF/telefone pessoal (Sherlocker), checagem não oficial de WhatsApp (Baileys), telefone pessoal do decisor, armazenamento de CPF.
- CLI: `bx prospect-receita --estabelecimentos Estabelecimentos*.zip --empresas Empresas*.zip --socios Socios*.zip`.
- Tela: **Prospecção BR**. Importa também o `leads_com_socios.csv` do script antigo.

## Scanner do Chatwoot

Somente leitura. Lê todas as contas, caixas (WhatsApp, e-mail, Instagram, Facebook), conversas da janela e o histórico de cada uma; junta a leitura da Meta (qualidade, limite e Calling API de cada número; status dos modelos).

- Classifica cada resposta: robô de atendimento, SAIR, reclamação, positiva, negativa, pergunta, humana.
- Agrupa por **abertura** (1º texto nosso, com nome e números normalizados) e mede leitura, falha, resposta humana, positiva, SAIR e reclamação.
- Gera achados "bem/mal" com limiares do playbook da Core (reclamação ≥ 1%, falha ≥ 20%, SAIR ≥ 3%, resposta ≥ 8% bom / < 2% ruim, número YELLOW/RED, texto "vimos seu interesse", 5+ pessoas esperando resposta, primeira resposta > 60 min).
- **Separação Core × Binary**: o snapshot é dividido por conta do Chatwoot (`BX_CHATWOOT_ACCOUNTS`); cada workspace só grava e vê a própria parte.
- Varredura: `bx scanner --saida snap.json` (fora do servidor, onde o token está) e **Importar snapshot** na tela; ou **Varrer agora** se o servidor tiver `BX_CHATWOOT_TOKEN` no cofre e a integração `scanner` fora de `off`.
- O JSON tem dado pessoal: nunca versionar.

## Rotinas

`bx/routines/catalog.py` registra, por agente, passos, travas, regras do dono, métricas, o que funcionou, o que falhou e onde aquilo está na plataforma. A aba **Pedido × implementado** compara o prompt mestre com o estado atual. Tela: **Rotinas**.
