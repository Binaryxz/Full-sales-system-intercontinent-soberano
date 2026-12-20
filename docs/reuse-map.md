# Mapa de reuse

Arquivo original → módulo novo → testes que provam a equivalência → mudança.
Status: **portado** (já no monorepo, com teste), **planejado** (fase indicada), **mantido** (roda
como worker atrás de contrato, sem reescrita).

## agent_monitor_core (Atendimento Core)

| Original | Módulo novo | Testes | Mudança | Status |
| --- | --- | --- | --- | --- |
| `ops/wati_ops.py` `cmd_disparar`: lotes intercalados A/B/C, estratificação por público, pesos | `bx.experiments.dispatch.interleave` | `test_experiments.py::test_interleave_*` | Atribuição persistida antes do envio; lotes por braço continuam intercalados | portado |
| `ops/wati_ops.py` `z_teste`, `n_necessario` | `bx.experiments.stats` | `test_experiments.py::test_stats_*` | Igual, com testes numéricos | portado |
| `ops/wati_ops.py` `spam_recente`, `conta_travada` (trava em tempo real) | `bx.experiments.guardrails.channel_health` | `test_experiments.py::test_channel_health_*` | Recebe contagens do adaptador; não consulta o Wati direto | portado |
| `ops/wati_ops.py` `pausado` (arquivo `PAUSA`, fim de semana) | `bx.policy.kill_switch` + `bx.policy.windows` | `test_policy.py` | Kill switch no banco por escopo; janela por mercado | portado |
| `ops/experimentos.json` (pré-registro, decisão, resultado) | tabelas `experiment`, `experiment_arm` | `test_experiments.py` | Mesmo conteúdo, versionado no Postgres | portado |
| `agent_monitor/responder.py` `Decision` (responder/transferir/ignorar/descadastrar) | `bx.agents.conversation.Decision` | herdar `tests/test_responder*.py` | Schema igual; ação vira proposta que passa pela política | Fase 3 |
| `agent_monitor/realtime.py` debounce, takeover, SLA | `bx.agents.conversation.runtime` | herdar testes de realtime | Estado no Postgres em vez de SQLite | Fase 3 |
| `agent_monitor/knowledge/core.md` | `KnowledgeDocument` workspace Core | golden set Core | Versionado e aprovado | Fase 3 |

## agent_monitor (Binary: Wati/Chatwoot)

| Original | Módulo novo | Testes | Mudança | Status |
| --- | --- | --- | --- | --- |
| `sources/chatwoot.py`, `sources/wati.py` | `bx.ingest.chatwoot`, `bx.ingest.wati` | `test_ingest.py` (fixtures) | Normaliza para `Person`/`Conversation`/`Message` com `IdentityMapping` | portado (read-only) |
| `filters.py` (bots, ruído) | `bx.ingest.filters` | herdar `test_filters.py` | — | Fase 1b |
| `pending_report.py`, `noresponse.py`, `conversion.py`, `report.py` | métricas `MetricDefinition` + visão executiva | herdar testes | Métricas com definição versionada | Fase 1b |
| `prospect.py`, `experiment.py` | `bx.experiments` + plays | herdar testes | Unificado com o motor novo | Fase 2 |

## Agentic_Prospeccao_europa

| Original | Módulo novo | Testes | Mudança | Status |
| --- | --- | --- | --- | --- |
| `experiments.py` `Allocator` | `bx.experiments.allocator` | `test_experiments.py::test_all_paused_*` | **Zero braços elegíveis = nenhum envio**; assignment imutável | portado |
| `experiments.py` `apply_guardrails` | `bx.experiments.guardrails.evaluate_arm` | `test_experiments.py::test_guardrail_*` | Mesmos limites, configuráveis por frente | portado |
| `consent.py`, `db.py` (consent, supressão) | `bx.policy.consent` | `test_policy.py` | Por pessoa × canal × finalidade × workspace | Fase 2 |
| `sources/*` (Companies House, FCA, CRO, OpenCorporates) | `bx.sources.*` | herdar testes | Atrás de `Source` com proveniência | Fase 3 |
| `icp.py` | `bx.scoring.icp` com `ScoreReason` | herdar testes | Score explicável | Fase 3 |
| `crm_twenty.py` | `bx.adapters.twenty` | herdar testes | Nunca regride etapa movida por vendedor | Fase 2 |
| `dispatcher.py`, `email_out.py` | outbox + plays | herdar testes | Sem troca de variante no envio | Fase 2 |

## Momentum (TypeScript)

| Original | Módulo novo | Mudança | Status |
| --- | --- | --- | --- |
| `src/**` inteiro | `workers/momentum` | Mantido como worker; fala com a plataforma por contrato HTTP versionado | mantido (Fase 3) |
| `src/play.ts` (histórico passo a passo) | modelo `Run`/`RunStep` | Conceito adotado para todos os plays | Fase 2 |

## Omnichannel_integrated (Voz)

| Original | Módulo novo | Testes | Mudança | Status |
| --- | --- | --- | --- | --- |
| `policy.py` `check`, `next_window` | `bx.policy.voice` | `test_policy.py::test_voice_*` | Consentimento vem do registro central, não de etiqueta | portado |
| `service.py`, `voice/elevenlabs.py`, `gateway/*` | `workers/voice` | herdar testes | Atrás do outbox | Fase 3 |

## Agent_Audit_ads

| Original | Módulo novo | Mudança | Status |
| --- | --- | --- | --- |
| `ads_audit/**` | `bx.audit_ads` (read-only) | Achados viram `Signal` e métricas na visão executiva | Fase 3 |
