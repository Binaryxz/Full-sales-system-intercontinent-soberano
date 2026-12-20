# Riscos e decisões pendentes

Ordenados por impacto. "Bloqueia" indica a fase que não avança sem resolver.

| # | Risco | Bloqueia | Ação |
| --- | --- | --- | --- |
| R1 | Alocador libera envio com todos os braços pausados | Fase 2 (qualquer envio) | Corrigido no motor novo (`bx.experiments`) com testes; patch do legado pronto em branch local |
| R2 | Tokens no histórico Git dos repos legados (relato do diretor) | Fase 1 homologação | Rotacionar **todos** os tokens Wati, Chatwoot, Meta, Anthropic, ElevenLabs, Twenty, Apify, Instagram. Não migrar valores antigos. Varrer histórico completo com gitleaks nas 21 branches |
| R3 | O ambiente de desenvolvimento tem credencial ativa para Wati, Chatwoot, Meta, cPanel e Portainer de produção | Sempre | Testes e dev nunca usam esses hosts. Adaptadores reais exigem `BX_INTEGRATION_MODE` explícito e allowlist; padrão `off` |
| R4 | Regras divergentes entre playbooks (`PLAYBOOK.md`, `APRENDIZADOS.md`, `REFERENCIAS.md`, prompts) | Fase 2 | Converter em policy packs versionados; documento legado deixa de mudar comportamento |
| R5 | Treino com conversas do Chatwoot e ligações | Fase 5 | Exige base legal por finalidade (LGPD/UK GDPR/GDPR), aviso aos titulares, pseudonimização, retenção e aprovação. Ligações: disclosure e consentimento de gravação na jurisdição. Sem isso, os dados ficam fora do dataset |
| R6 | "Todos os datasets do mundo" | Fase 5 | Cada dataset entra só com licença compatível com uso comercial, card, revisão fixada e decontaminação. Muitos datasets do Hub são não comerciais ou têm PII |
| R7 | Isolamento Binary × Core | Fase 1 | Workspace é fronteira dura no servidor (todas as queries filtram por workspace; testes de vazamento) |
| R8 | Painéis legados com token em query string / Basic Auth único | Fase 1 | Substituídos por sessão com cookie HttpOnly + RBAC; OIDC na sequência |
| R9 | Template utility usado com pitch comercial (E1/E2 da Core) | Fase 2 | Política: primeiro toque só com template cuja categoria corresponde ao conteúdo; já há campeão honesto (E2_C) |
| R10 | Estado dos leads da Core guardado em atributos do Wati | Fase 3 | Plataforma vira fonte de verdade; Wati recebe espelho por campo com dono definido |

## Decisões que precisam do diretor (não bloqueiam o trabalho offline)

1. Provedor OIDC (Google Workspace, Microsoft Entra ou Keycloak próprio).
2. Instâncias de homologação de Chatwoot, Wati (número de teste) e Twenty.
3. Responsável jurídico que aprova os policy packs BR, UK e DE.
4. Hardware para modelos autohospedados (GPU, memória) e orçamento de treino.
5. Quem aprova releases e datasets (RBAC: `approver`, `data_steward`).

## R11 — Binary AI OS · Polímata (MCP de criação e treino de IAs) — 2026-12-20

- **Token exposto no chat.** O token do MCP foi colado em texto na conversa. Ele foi guardado como segredo de rede do
  ambiente (injetado pelo proxy, fora do código, do banco e dos logs), mas **deve ser rotacionado** e o novo valor
  cadastrado só pelo cofre (`BX_POLIMATA_TOKEN` em produção).
- **Modelos "abliterated".** O catálogo do Polímata (`listar_modelos`) tem modelos locais com a recusa de segurança removida
  (qwen3.6/3.8, deepseek-v4-flash, glm-5.3-flash, qwen3-coder). Eles **não podem falar com cliente** sem a camada de
  política da plataforma na frente (gate R0–R4, consentimento, supressão, aprovação R3, guardrails de alegação).
  Regra: saída de modelo nunca libera envio; o gate decide.
- **Treino.** `treinar_na_forja` é R3 (papel admin/director/data_steward) e no workspace Core fica negado até haver
  autorização registrada (`integration_setting.config.core_training_authorized`). Dados do Chatwoot e de ligações
  só entram em treino com base legal, minimização e anonimização aprovadas (ver R4/R5).
- **Integração nasce `off`.** Leituras (status, IAs, modelos, Forja) funcionam sempre; ações exigem modo ≠ off, sem kill
  switch, e são auditadas (`ai.denied`/`ai.simulated`/`ai.called`). `matar` é sempre permitido a quem age.
