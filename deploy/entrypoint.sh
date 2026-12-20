#!/bin/sh
set -e
# Espera o Postgres, roda bootstrap (idempotente) e sobe a API.
i=0
until python -c "import os,sqlalchemy as s;s.create_engine(os.environ['BX_DATABASE_URL']).connect().close()" 2>/dev/null; do
  i=$((i+1)); [ $i -gt 60 ] && echo "banco indisponível" && exit 1; sleep 2
done
bx bootstrap
exec bx serve --host 0.0.0.0 --port 8000
