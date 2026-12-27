"""Ponto de entrada para o Flux Orbit (procura app.py na raiz): mesmo fluxo de deploy/start.sh.

Espera o banco, roda o bootstrap idempotente (migra, semeia, admin inicial) e sobe a API.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SERVER = ROOT / "server"
os.environ.setdefault("BX_APP_ROOT", str(SERVER))
os.environ.setdefault("BX_WEB_DIST", str(ROOT / "web" / "dist"))
os.chdir(SERVER)


def banco_embutido() -> None:
    """Sem BX_DATABASE_URL/DATABASE_URL (Orbit sem Postgres gerenciado): Postgres embutido (pgserver), com os dados
    na pasta persistente do app. Serve para homologação com 1 instância; em produção use um Postgres gerenciado."""
    if os.environ.get("BX_DATABASE_URL") or os.environ.get("DATABASE_URL"):
        return
    import pgserver
    base = Path("/app") if Path("/app").is_dir() and os.access("/app", os.W_OK) else ROOT
    pgdata = Path(os.environ.get("BX_PGDATA", base / "bxdata" / "pg"))
    pgdata.parent.mkdir(parents=True, exist_ok=True)
    srv = pgserver.get_server(pgdata, cleanup_mode=None)
    os.environ["BX_DATABASE_URL"] = srv.get_uri()
    print(f"[app] Postgres embutido em {pgdata}", flush=True)


def esperar_banco() -> None:
    import sqlalchemy as sa

    from bx.settings import get_settings
    for _ in range(60):
        try:
            sa.create_engine(get_settings().database_url).connect().close()
            return
        except Exception:
            time.sleep(2)
    sys.exit("banco indisponível")


if __name__ == "__main__":
    banco_embutido()
    esperar_banco()
    bx = [sys.executable, "-m", "bx.cli"]
    subprocess.run([*bx, "bootstrap"], check=True)
    os.execv(sys.executable, [*bx, "serve", "--host", "0.0.0.0", "--port", os.environ.get("PORT") or os.environ.get("APP_PORT", "8000")])
