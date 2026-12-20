"""Configuração por variável de ambiente. Segredos nunca têm valor padrão."""
from __future__ import annotations

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BX_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://bx:bx@localhost:5432/bx"
    env: str = "dev"                         # dev, test, homolog, prod
    session_hours: int = 12
    cookie_secure: bool = True               # só False em dev local sem HTTPS
    allowed_origins: str = ""                # CSV; vazio = mesmo domínio
    login_max_attempts: int = 5              # por e-mail em 15 min
    # Leitura de sistemas reais (Chatwoot, Wati) é desligada por padrão: precisa de URL de
    # HOMOLOGAÇÃO explícita e desta flag. Nunca aponte para produção sem decisão registrada.
    allow_live_read: bool = False
    # Binary AI OS · Polímata (fábrica de IAs + Forja de treino), via MCP JSON-RPC.
    # O token vem de secret (BX_POLIMATA_TOKEN) ou é injetado pelo proxy de saída; nunca vai para o banco.
    polimata_url: str | None = None
    polimata_token: SecretStr | None = None


def _normalize_db_url(url: str) -> str:
    # Plataformas (Orbit, Heroku etc.) entregam postgres:// ou postgresql:// — o driver aqui é o psycopg 3.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@lru_cache
def get_settings() -> Settings:
    import os
    s = Settings()
    if "BX_DATABASE_URL" not in os.environ and os.environ.get("DATABASE_URL"):
        s.database_url = os.environ["DATABASE_URL"]
    s.database_url = _normalize_db_url(s.database_url)
    return s
