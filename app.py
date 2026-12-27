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
    esperar_banco()
    bx = [sys.executable, "-m", "bx.cli"]
    subprocess.run([*bx, "bootstrap"], check=True)
    os.execv(sys.executable, [*bx, "serve", "--host", "0.0.0.0", "--port", os.environ.get("PORT") or os.environ.get("APP_PORT", "8000")])
