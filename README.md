# Binary XZ — Sistema Unificado de Receita e Agentes

Monólito modular que une agent_monitor_core, agent_monitor, Agentic_Prospeccao_europa, Momentum,
Omnichannel_integrated e Agent_Audit_ads. Documentos de decisão em `docs/`
(baseline, riscos, mapa de reuso).

- `server/` — domínio e API (FastAPI, SQLAlchemy, Postgres, Alembic). CLI `bx`.
- `web/` — painel React + TypeScript (pt-BR, en-GB, de-DE), servido pela própria API a partir de `web/dist`.

## Rodar local

```bash
cd server && python -m venv .venv && .venv/bin/pip install -e '.[dev]'
export BX_DATABASE_URL=postgresql+psycopg://bx:bx@localhost:5432/bx BX_COOKIE_SECURE=false
.venv/bin/bx migrate && .venv/bin/bx seed && .venv/bin/bx seed-demo
.venv/bin/bx create-user voce@binaryxz.com "Seu Nome" --role binary=director   # senha pedida no terminal
(cd ../web && npm ci && npm run build)
.venv/bin/bx serve   # http://127.0.0.1:8000
```

Tudo nasce desligado: integrações em `off`, volume autorizado 0, catálogo legado pendente de aprovação.

## Testes

```bash
cd server && .venv/bin/python -m pytest                  # sem banco: testes de domínio; os de API são pulados
BX_TEST_DATABASE_URL=postgresql+psycopg://…/bx_test .venv/bin/python -m pytest   # banco descartável: suíte completa
cd web && npm run typecheck
E2E_DIRECTOR_PW=… E2E_ANALYST_PW=… node web/e2e/smoke.cjs                         # API no ar com seed + 2 usuários
```

## Binary AI OS · Polímata

`BX_POLIMATA_URL` aponta para o MCP; o token vem do cofre em `BX_POLIMATA_TOKEN`. Leituras são livres; ações
(criar/rodar/treinar/aprovar) exigem a integração fora de `off`, sem kill switch, com papel adequado, e são auditadas.

## Radar de concorrentes

Monitoramento de site, notícias e Instagram dos concorrentes por produto, "onde estamos pior" e análise comparativa. Ver [docs/radar.md](docs/radar.md).

## Redes sociais

Fila de aprovação, publicados e métricas da fábrica de conteúdo (repo `Binaryxz/deepfake`), com aprovação por papel e auditada. Ver [docs/social.md](docs/social.md).
