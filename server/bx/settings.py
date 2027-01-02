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
    # IA do radar (API compatível com OpenAI do Binary AI OS). A chave vem só de variável de ambiente/cofre.
    radar_ai_url: str = "https://binaryplat.app.runonflux.io/v1"
    radar_ai_key: SecretStr | None = None
    radar_ai_model: str = "qwen3.6-binary-35b-a3b"
    # Binary plat como executor (chat + RAG). Chave no cofre, com política só de chat/RAG (sem carteira).
    binary_plat_url: str = "https://binaryplat.app.runonflux.io/v1"
    binary_plat_key: SecretStr | None = None
    binary_plat_model: str = "qwen3.6-binary-35b-a3b"   # o "flash" antigo saiu da lista da plat
    # IA Geral: "binary" = modelo obliterado da Binary plat com as mesmas ferramentas; "anthropic" = Opus.
    # Só os workspaces listados usam o modelo da Binary (o Core não manda dados à Binary sem governança).
    ia_geral_motor: str = "binary"
    ia_geral_binary_modelo: str = "qwen3.6-binary-35b-a3b"
    ia_geral_binary_workspaces: str = "binary"
    ia_geral_binary_stream: bool = False   # False = uma chamada só, como o conector da Binary (mais estável)
    # Screening dos canais (só leitura): roda sozinho depois do boot e a cada 24 h.
    screening_auto: bool = True
    screening_workspace: str = "binary"
    reunioes_a_partir_padrao: str = "2027-01-04"   # só preenche onde ninguém definiu; vazio desliga
    # Heartbeat do executor: liga o laço em segundo plano (padrão desligado; o modo de cada workspace manda).
    executor_heartbeat: bool = False
    executor_tick_s: int = 60
    # Agendador do radar dentro da API (uma instância por vez, por advisory lock no Postgres).
    # Ligado por padrão no servidor; em dias úteis só coleta à noite, para não disputar a IA com o atendimento.
    radar_scheduler: bool = True
    radar_tick_seconds: int = 60
    # Instagram via Graph API (Business Discovery): conta Instagram Business da Binary + token Meta.
    radar_ig_user_id: str | None = None
    meta_token: SecretStr | None = None
    graph_url: str = "https://graph.facebook.com/v21.0"
    # Notícias: GDELT (aberto, 1 req/5 s) + feeds RSS setoriais filtrados pelo nome do concorrente.
    # Fábrica de conteúdo (repo Binaryxz/deepfake, fabrica/): pasta FABRICA_DATA com fabrica.sqlite e mídias.
    fabrica_data: str | None = None
    # Scanner das operações (somente leitura). Token do Chatwoot só por variável/cofre; vazio = só importação de snapshot.
    chatwoot_url: str = "https://chat.binaryxz.com"
    chatwoot_token: SecretStr | None = None
    # Conta do Chatwoot -> workspace. A Core (conta 9) nunca aparece no workspace da Binary e vice-versa.
    chatwoot_accounts: str = "2=binary,3=binary,8=binary,10=binary,9=core"
    # Prospecção Brasil: busca pública (Brave Search) para o enriquecimento; vazio = enriquecimento indisponível.
    brave_key: SecretStr | None = None
    # Marca da fábrica -> workspace (prefixo do slug). Marca sem workspace não aparece em lugar nenhum.
    social_brands: str = "core-=core,binaryxz-=binary"
    radar_gdelt_url: str = "https://api.gdeltproject.org/api/v2/doc/doc"
    radar_news_feeds: str = ("https://finsidersbrasil.com.br/feed/,https://agfeed.com.br/feed/")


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
