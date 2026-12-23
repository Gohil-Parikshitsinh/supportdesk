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

    # W4A-010: the same SSRF allowlist, applied at *tool-call* time, not
    # just at import time -- `app/services/tools/client.py::call_tool`
    # used to send every request straight to `tool.base_url` with no
    # validation at all (import-time validation alone only ever checks
    # the OpenAPI *spec* URL, never the `servers`/base URL the importer
    # pulls out of that spec and stores -- a spec hosted on a legitimate
    # public URL can still declare a `servers` entry pointing at a
    # private/internal address). Same per-deployment allowlist shape and
    # same default values as `allowed_tool_import_hosts` (this project's
    # own dev setup's mock-tenant services, which intentionally run on a
    # private Docker network) -- see app/services/tools/ssrf_guard.py.
    allowed_tool_execution_hosts: list[str] = [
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

    # --- Phase 5: guardrails and handoff ---
    # "production" (default) selects ProductionGuardrails/
    # ProductionHandoffService/LangfuseTracer; "basic" selects Phase 4's
    # BasicGuardrails/DbHandoffService/LogTracer -- see
    # app/contracts/registry.py.
    guardrails_impl: str = "production"
    handoff_service_impl: str = "production"
    tracer_impl: str = "production"
    # "presidio" (spaCy NLP + Presidio analyzer/anonymizer, plus the
    # custom India recognizers) or "regex" (the Phase 4 BasicGuardrails
    # patterns, extended -- forced automatically if the spaCy model
    # can't be loaded; see app/guardrails/pii.py). Settable so an
    # operator can force the lighter-weight path even when the model is
    # available (e.g. resource-constrained deploys).
    pii_engine: str = "presidio"
    # injection_score >= this refuses the turn outright (same semantics
    # as BasicGuardrails._HARD_REFUSE_THRESHOLD, now backed by the
    # heuristic+LLM-classifier blend in app/guardrails/injection.py).
    injection_refuse_threshold: float = 0.6
    # The heuristic-only score band in which the LLM classifier is
    # additionally consulted (a score already >= the upper bound is
    # confidently malicious without needing a model call; a score below
    # the lower bound is confidently benign) -- see docs/DECISIONS.md.
    injection_llm_lower_threshold: float = 0.2
    injection_llm_upper_threshold: float = 0.6
    # grounding.score below this means "not supported" (GroundingResult.supported).
    grounding_support_threshold: float = 0.6
    # Model name tag recorded on grounding-judge spans/traces -- get_llm()
    # itself is the one place the model is actually selected (LLM_MODEL),
    # this is only a label for "which role was this call playing".
    judge_model: str = "grounding-judge"
    # Repeated-failure handoff heuristic (see ProductionGuardrails.decide_handoff's
    # own docstring for why this is tracked per (tenant_id, masked user_text)
    # rather than truly per-conversation -- a documented Guardrails protocol
    # limitation, docs/DECISIONS.md P5-004).
    repeated_failure_window_seconds: float = 600.0
    repeated_failure_threshold: int = 3

    # --- Phase 5: tracing (Langfuse) ---
    # Unset (the default) -> LangfuseTracer falls back to LogTracer
    # behavior without failing the request (see docs/DECISIONS.md P5-006).
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str = "http://localhost:3300"

    # --- Phase 5: usage ---
    # TTL for the Redis-cached daily usage rollup (app/usage/service.py) --
    # GET /v1/usage always recomputes from raw usage_events/conversations/
    # handoffs if the cache is missing or stale, so a short TTL only
    # affects how often that aggregation query re-runs, never correctness.
    usage_rollup_cache_ttl_seconds: int = 300


@lru_cache
def get_settings() -> Settings:
    return Settings()
