"""Chooses the concrete implementation behind every Phase 4/5 extension
point, by `Settings`. This is the one module Phase 5 is expected to
change wholesale (new `Guardrails`/`HandoffService`/`Tracer` classes
slotted in here) without touching `app/agent/graph.py`, which only ever
calls `get_guardrails()`/`get_handoff_service()`/`get_tracer()`/`get_llm()`.

Phase 5: the defaults are now the production implementations
(`ProductionGuardrails`/`ProductionHandoffService`/`LangfuseTracer`) --
`BasicGuardrails`/`DbHandoffService`/`LogTracer` stay fully available and
tested (`api/tests/test_contracts_*.py` still exercise them directly) and
are selectable via `settings.guardrails_impl`/`handoff_service_impl`/
`tracer_impl` for anyone who wants Phase 4's simpler, model-free
defaults back (e.g. a deploy with neither a Presidio/spaCy model nor an
LLM configured at all).
"""

from functools import lru_cache

from app.contracts.guardrails import BasicGuardrails, Guardrails
from app.contracts.handoff import DbHandoffService, HandoffService
from app.contracts.llm import LLMClient
from app.contracts.testing import FakeLLM
from app.contracts.tracer import LogTracer, Tracer
from app.core.config import get_settings


@lru_cache
def get_llm() -> LLMClient:
    settings = get_settings()
    if settings.llm_provider == "fake":
        return FakeLLM()
    if settings.llm_provider == "anthropic":
        from app.llm.anthropic_client import AnthropicLLM

        return AnthropicLLM(
            api_key=settings.llm_api_key or "",
            model=settings.llm_model,
            base_url=settings.llm_base_url,
        )
    if settings.llm_provider == "openai_compatible":
        from app.llm.openai_compatible import OpenAICompatibleLLM

        return OpenAICompatibleLLM(
            api_key=settings.llm_api_key or "",
            model=settings.llm_model,
            base_url=settings.llm_base_url,
        )
    raise ValueError(f"Unknown LLM_PROVIDER: {settings.llm_provider!r}")


@lru_cache
def get_guardrails() -> Guardrails:
    settings = get_settings()
    if settings.guardrails_impl == "basic":
        return BasicGuardrails()
    from app.guardrails.service import ProductionGuardrails

    return ProductionGuardrails()


@lru_cache
def get_handoff_service() -> HandoffService:
    settings = get_settings()
    if settings.handoff_service_impl == "basic":
        return DbHandoffService()
    from app.handoff.service import ProductionHandoffService

    return ProductionHandoffService()


@lru_cache
def get_tracer() -> Tracer:
    settings = get_settings()
    if settings.tracer_impl == "basic":
        return LogTracer(mask=get_guardrails().mask_for_logs)
    from app.tracing.langfuse_tracer import LangfuseTracer

    return LangfuseTracer(mask=get_guardrails().mask_for_logs)
