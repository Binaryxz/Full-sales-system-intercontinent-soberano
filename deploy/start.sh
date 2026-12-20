#!/bin/sh
# Início sem Docker (Orbit/Nixpacks): espera o banco, bootstrap idempotente e API na porta $PORT (padrão 8000).
set -e
cd "$(dirname "$0")/../server"
export BX_APP_ROOT="$PWD" BX_WEB_DIST="${BX_WEB_DIST:-$PWD/../web/dist}"
i=0
until python -c "from bx.settings import get_settings;import sqlalchemy as s;s.create_engine(get_settings().database_url).connect().close()" 2>/dev/null; do
  i=$((i+1)); [ $i -gt 60 ] && echo "banco indisponível" && exit 1; sleep 2
done
bx bootstrap
exec bx serve --host 0.0.0.0 --port "${PORT:-8000}"
