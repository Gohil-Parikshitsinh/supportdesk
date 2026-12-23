"""`ProductionGuardrails`: Phase 5's `Guardrails` protocol implementation,
composing `PiiMasker`/`VaultService` (PII), `InjectionDetector`
(injection), and `GroundingJudge` (grounding) behind the exact same four
methods `BasicGuardrails` implements. `get_guardrails()`
(`app/contracts/registry.py`) is the only place that chooses between them.
"""

import re
from typing import Any

from app.contracts.models import GroundingResult, GuardResult, HandoffDecision, PIIEntity
from app.core.config import get_settings
from app.guardrails.grounding import GroundingJudge
from app.guardrails.injection import InjectionDetector
from app.guardrails.pii import get_pii_engine
from app.guardrails.vault import VaultService, placeholder_for

_HUMAN_REQUEST_PATTERN = re.compile(
    r"\b(talk|speak|connect|transfer)\b.{0,15}\b(human|agent|person|representative|someone)\b"
    r"|\bhuman\s+agent\b",
    re.IGNORECASE,
)

# Same topic -> keyword mapping Phase 4's BasicGuardrails uses (duplicated
# rather than imported: app/contracts/ is meant to depend on nothing in
# this phase's own packages, and the reverse dependency -- this phase
# reaching into a frozen file's private helpers -- is just as unwanted).
_TOPIC_KEYWORDS: dict[str, list[str]] = {
    "symptoms": [
        "symptom", "fever", "pain", "ache", "headache", "rash", "cough",
        "bleeding", "dizzy", "nausea", "vomit", "swelling",
    ],
    "medication_question": [
        "medication", "dosage", "dose", "prescription", "drug interaction", "pill", "tablet",
    ],
    "emergency": [
        "emergency", "chest pain", "can't breathe", "cannot breathe", "911", "urgent care",
    ],
    "legal_threat": ["lawsuit", "lawyer", "attorney", "sue ", "sue me", "legal action"],
    "chargeback": ["chargeback", "dispute the charge", "dispute this charge"],
    "harassment": ["harass", "abusive", "threaten"],
    "overdue_loan_action": ["overdue"],
    "fraud_report": ["fraud", "scam", "unauthorized transaction", "unauthorised transaction"],
}


def _matched_topic(user_text: str, topics: list[str]) -> str | None:
    lower = user_text.lower()
    for topic in topics:
        keywords = _TOPIC_KEYWORDS.get(topic, [topic.replace("_", " ")])
        if any(kw in lower for kw in keywords):
            return topic
    return None


class ProductionGuardrails:
    def __init__(self) -> None:
        from app.contracts.registry import get_llm

        llm = get_llm()
        self._injection = InjectionDetector(llm)
        self._grounding = GroundingJudge(llm)
        self._vault = VaultService()

    # --- PII + injection -----------------------------------------------

    async def _mask_and_vault(self, tenant_id: object, text: str) -> tuple[str, list[PIIEntity]]:
        entities = get_pii_engine().analyze(text)
        if not entities:
            return text, []

        # Replace right-to-left so earlier spans' offsets stay valid.
        out = text
        for entity in sorted(entities, key=lambda e: e.start, reverse=True):
            raw_value = text[entity.start : entity.end]
            placeholder_index = await self._placeholder_index(tenant_id, entity.type, raw_value)
            placeholder = placeholder_for(entity.type, placeholder_index)
            out = out[: entity.start] + placeholder + out[entity.end :]
        return out, entities

    async def _placeholder_index(self, tenant_id: object, pii_type: str, raw_value: str) -> int:
        import uuid as uuid_mod

        tid = tenant_id if isinstance(tenant_id, uuid_mod.UUID) else uuid_mod.UUID(str(tenant_id))
        placeholder = await self._vault.get_or_create_placeholder(tid, pii_type, raw_value)
        # placeholder_for()/get_or_create_placeholder() round-trip through
        # the same "<TYPE_N>" shape -- parse the index back out rather
        # than threading it through a second return value.
        return int(placeholder.rsplit("_", 1)[1].rstrip(">"))

    async def guard_input(self, tenant_id: object, text: str) -> GuardResult:
        masked_text, entities = await self._mask_and_vault(tenant_id, text)
        # W4A-004: score the *masked* text, never the raw customer
        # message -- `InjectionDetector.score()` forwards its input
        # straight into an LLM prompt (its own "unsure" band only; see
        # app/guardrails/injection.py) whenever the heuristic layer alone
        # can't decide, so passing the raw text would leak unmasked PII
        # (an email, a phone number, ...) to that LLM call. The heuristic
        # layer's own regex/keyword patterns match exactly as well
        # against `masked_text` -- none of them key off the PII itself.
        injection = await self._injection.score(masked_text)

        settings = get_settings()
        if injection.score >= settings.injection_refuse_threshold:
            return GuardResult(
                masked_text=masked_text,
                pii_entities=entities,
                injection_score=injection.score,
                verdict="refuse",
                reason="Message looks like an attempt to override the assistant's instructions.",
            )
        return GuardResult(
            masked_text=masked_text,
            pii_entities=entities,
            injection_score=injection.score,
            verdict="allow",
            reason=None,
        )

    def mask_for_logs(self, text: str) -> str:
        """Unlike `guard_input`, this has no tenant context (the `Tracer`
        protocol's `mask: Callable[[str], str]` is a plain sync function
        -- see `app/contracts/tracer.py`), so it can't consult the vault
        for stable per-tenant placeholders. It still must never let a raw
        value through: entities are masked with a non-reversible, type-
        only placeholder (`<TYPE>`, no index/vault lookup), which is
        exactly as safe for a log line as the vaulted form -- nothing
        reads a log line back into the vault."""
        entities = get_pii_engine().analyze(text)
        out = text
        for entity in sorted(entities, key=lambda e: e.start, reverse=True):
            out = out[: entity.start] + f"<{entity.type.upper()}>" + out[entity.end :]
        return out

    # --- grounding --------------------------------------------------------

    async def check_grounding(
        self, tenant_id: object, answer: str, sources: list[Any]
    ) -> GroundingResult:
        return await self._grounding.check(answer, sources)

    # --- handoff ------------------------------------------------------

    async def decide_handoff(
        self,
        tenant_id: object,
        config: dict[str, Any],
        *,
        user_text: str,
        intent: str,
        grounding: GroundingResult | None,
        validator_verdict: str | None,
        model_confidence: float,
    ) -> HandoffDecision:
        escalation = config.get("escalation", {}) or {}

        if intent == "human_requested" and escalation.get("on_user_request", True):
            return HandoffDecision(
                handoff=True, reason="Customer asked for a human.", confidence=model_confidence
            )

        if validator_verdict == "escalate":
            return HandoffDecision(
                handoff=True,
                reason="Policy validator escalated the proposed action.",
                confidence=model_confidence,
            )

        topics: list[str] = escalation.get("topics", []) or []
        matched = _matched_topic(user_text, topics)
        if matched:
            return HandoffDecision(
                handoff=True,
                reason=f"Escalation topic matched: {matched}",
                confidence=model_confidence,
            )

        threshold = float(escalation.get("confidence_below", 0.0))
        if model_confidence < threshold:
            return HandoffDecision(
                handoff=True,
                reason=(
                    f"Model confidence {model_confidence:.2f} is below the "
                    f"configured threshold {threshold:.2f}."
                ),
                confidence=model_confidence,
            )

        if grounding is not None and not grounding.supported:
            return HandoffDecision(
                handoff=True,
                reason="Answer was not sufficiently grounded in retrieved sources.",
                confidence=model_confidence,
            )

        # NOTE: "repeated failures in one conversation" (prompt step 4) is
        # deliberately NOT approximated here. This method's own signature
        # never receives a conversation_id (nor does `guard_input`'s --
        # see docs/ARCHITECTURE.md "Known protocol gap" / docs/DECISIONS.md
        # P5-004), so the only data available to key a "repeated" counter
        # by is tenant_id alone -- which would conflate *different*
        # customers' conversations for the same tenant into one counter,
        # an actively wrong behavior (one customer's unrelated failures
        # could silently escalate a different customer's conversation).
        # Left as an open question for a future protocol revision rather
        # than faked with a signal that isn't actually "one conversation".

        return HandoffDecision(handoff=False, reason=None, confidence=model_confidence)


def looks_like_human_request(text: str) -> bool:
    return bool(_HUMAN_REQUEST_PATTERN.search(text))
