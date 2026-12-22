"""Chooses the concrete implementation behind every Phase 4/5 extension
point, by `Settings`. This is the one module Phase 5 is expected to
change wholesale (new `Guardrails`/`HandoffService`/`Tracer` classes
slotted in here) without touching `app/agent/graph.py`, which only ever
calls `get_guardrails()`/`get_handoff_service()`/`get_tracer()`/`get_llm()`.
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
    return BasicGuardrails()


@lru_cache
def get_handoff_service() -> HandoffService:
    return DbHandoffService()


@lru_cache
def get_tracer() -> Tracer:
    return LogTracer(mask=get_guardrails().mask_for_logs)
