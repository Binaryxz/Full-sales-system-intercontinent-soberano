# syntax=docker/dockerfile:1
# Binary XZ — API + painel em uma imagem. Sem segredos na imagem.
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
# CA extra opcional (proxy corporativo) via secret de build: não fica na imagem
RUN --mount=type=secret,id=ca,required=false \
    if [ -f /run/secrets/ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/ca; fi; npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.13-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 BX_WEB_DIST=/app/web/dist BX_APP_ROOT=/app/server
WORKDIR /app/server
COPY server/pyproject.toml ./
COPY server/bx ./bx
COPY server/migrations ./migrations
COPY server/alembic.ini ./
RUN --mount=type=secret,id=ca,required=false \
    if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; pip install --no-cache-dir . && useradd -r -u 10001 bx
COPY --from=web /web/dist /app/web/dist
COPY deploy/entrypoint.sh /entrypoint.sh
USER bx
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
ENTRYPOINT ["/bin/sh", "/entrypoint.sh"]
