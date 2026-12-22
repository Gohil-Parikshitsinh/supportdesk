from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "development"

    database_url: str = (
        "postgresql+asyncpg://supportdesk_app:supportdesk_app@localhost:5432/supportdesk"
    )
    database_owner_url: str = (
        "postgresql+asyncpg://supportdesk_owner:supportdesk_owner@localhost:5432/supportdesk"
    )

    redis_url: str = "redis://localhost:6379/0"

    platform_admin_token: str = "change-me-in-env"

    cors_origins: list[str] = ["http://localhost:5173"]

    # Phase 2: Fernet key (44-char urlsafe-base64, `Fernet.generate_key()`)
    # used to encrypt tool API secrets and webhook signing secrets at rest.
    # The dev default below is NOT secret -- it is only so a fresh clone
    # works without extra setup; every real deployment must override it.
    secrets_key: str = "UM61RW4rj7JYpfvIHWl7XFaRcQBhRDVkufTE6MYbMq8="

    # Hosts the OpenAPI tool importer may fetch a spec URL from even though
    # they resolve to a private/loopback IP (the mock-tenant services and
    # local dev all run on localhost/compose-internal hostnames). Any other
    # private-IP host is rejected as a basic SSRF guard -- see
    # app/services/tools/openapi_import.py.
    allowed_tool_import_hosts: list[str] = [
        "localhost",
        "127.0.0.1",
        "kapda-co-mock",
        "carefirst-clinic-mock",
        "quicklend-mock",
    ]

    # --- Phase 1: retrieval ---
    # Base directory for the local-disk Storage implementation (a Docker
    # volume in docker-compose/production; see docs/DECISIONS.md P1-002
    # for why documents never go into Postgres).
    storage_dir: str = "/data/documents"
    # True selects FakeEmbeddingProvider/FakeReranker for the
    # /v1/retrieval/search endpoint (this sandbox's api/.env and CI);
    # false selects the Celery-RPC WorkerEmbeddingProvider/WorkerReranker
    # (docker-compose/production default). See docs/DECISIONS.md P1-001/002.
    retrieval_fake_providers: bool = False
    # Timeout for the blocking Celery round trip in WorkerEmbeddingProvider
    # / WorkerReranker.
    retrieval_worker_rpc_timeout_seconds: float = 30.0

    # --- Phase 4: agent core ---
    # "fake" (FakeLLM, every test/CI run -- never calls a real LLM),
    # "openai_compatible" (OpenAI, Groq, OpenRouter, Gemini's
    # OpenAI-compatible endpoint, Ollama) or "anthropic". See
    # app/contracts/registry.py::get_llm().
    llm_provider: str = "fake"
    llm_base_url: str | None = None
    llm_model: str = "gpt-4o-mini"
    llm_api_key: str | None = None
    # Per-connection WebSocket rate limit for /v1/chat/ws.
    chat_ws_rate_limit_messages: int = 20
    chat_ws_rate_limit_window_seconds: float = 10.0
    # Heartbeat ping interval for /v1/chat/ws.
    chat_ws_heartbeat_seconds: float = 20.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
