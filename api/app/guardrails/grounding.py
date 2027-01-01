"""`GroundingJudge`: an LLM judge (`get_llm()`) that checks each sentence
of the agent's answer against the cited sources, with a citation-marker
regex fallback (same logic Phase 4's `BasicGuardrails.check_grounding`
already used) if the judge's structured output is missing or malformed --
"never let a model call crash a turn" applies here same as everywhere
else in this phase.

Caveat (see docs/ARCHITECTURE.md "Known protocol gap"): `Guardrails.
check_grounding(tenant_id, answer, sources: list[Any])` only ever
receives citation *labels* (e.g. `"[1] Refund Policy p.3", not the actual
retrieved chunk text (`app/agent/graph.py::respond_node` builds
`sources_for_grounding` from `citation.label` alone) -- so the judge
cannot verify a claim's content against the source's content, only
whether a sentence that looks like a factual claim carries a citation
marker pointing at a real source. That's a materially weaker check than
"is this claim actually true per the source text", but it's the most a
judge can do with what this protocol passes it.
"""

import re
from dataclasses import dataclass
from typing import Any

from app.contracts.llm import LLMClient
from app.contracts.models import ChatMsg, GroundingResult
from app.core.config import get_settings

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_CITATION_MARKER = re.compile(r"\[(\d+)\]")

GROUNDING_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "is_factual_claim": {"type": "boolean"},
                    "supported": {"type": "boolean"},
                },
                "required": ["index", "is_factual_claim", "supported"],
            },
        }
    },
    "required": ["claims"],
}


@dataclass
class _Claim:
    index: int
    is_factual_claim: bool
    supported: bool


def _regex_fallback(sentences: list[str], n_sources: int) -> GroundingResult:
    """Phase 4's `BasicGuardrails.check_grounding` logic exactly -- every
    sentence is treated as a claim needing a valid `[n]` marker."""
    unsupported: list[str] = []
    cited = 0
    for sentence in sentences:
        markers = [int(m.group(1)) for m in _CITATION_MARKER.finditer(sentence)]
        if any(1 <= m <= n_sources for m in markers):
            cited += 1
        else:
            unsupported.append(sentence)
    score = cited / len(sentences) if sentences else 1.0
    threshold = get_settings().grounding_support_threshold
    return GroundingResult(
        score=score, supported=score >= threshold, unsupported_claims=unsupported
    )


class GroundingJudge:
    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    async def check(self, answer: str, sources: list[Any]) -> GroundingResult:
        sentences = [s.strip() for s in _SENTENCE_SPLIT.split(answer.strip()) if s.strip()]
        if not sentences or not sources:
            # Nothing to judge against (small talk, or an answer that
            # never needed a citation) -- trivially fully grounded, same
            # as BasicGuardrails.
            return GroundingResult(score=1.0, supported=True, unsupported_claims=[])

        n_sources = len(sources)
        numbered = "\n".join(f"{i}: {s}" for i, s in enumerate(sentences))
        source_list = "\n".join(f"[{i}] {s}" for i, s in enumerate(sources, start=1))
        messages = [
            ChatMsg(
                role="system",
                content=(
                    "[[GROUND]] You are a grounding judge for a customer support "
                    "assistant's answer. For each numbered sentence below, decide "
                    "whether it is a factual claim that needs to be backed by one of "
                    "the numbered sources, and if so, whether it carries a citation "
                    "marker like [1] that actually points at one of them. Greetings, "
                    "acknowledgements, and questions back to the customer are not "
                    "factual claims and never need a citation.\n\n"
                    f"Available sources:\n{source_list}\n\nSentences:\n{numbered}"
                ),
            ),
            ChatMsg(role="user", content=answer),
        ]
        try:
            response = await self._llm.complete(messages, response_schema=GROUNDING_SCHEMA)
        except Exception:  # noqa: BLE001 -- fall back rather than fail the turn
            return _regex_fallback(sentences, n_sources)

        parsed = response.parsed or {}
        raw_claims = parsed.get("claims")
        if not isinstance(raw_claims, list) or not raw_claims:
            return _regex_fallback(sentences, n_sources)

        claims: list[_Claim] = []
        for raw in raw_claims:
            if not isinstance(raw, dict):
                continue
            index = raw.get("index")
            if not isinstance(index, int) or not (0 <= index < len(sentences)):
                continue
            claims.append(
                _Claim(
                    index=index,
                    is_factual_claim=bool(raw.get("is_factual_claim", True)),
                    supported=bool(raw.get("supported", False)),
                )
            )
        if not claims:
            return _regex_fallback(sentences, n_sources)

        # W4A-009: every sentence must be covered by the judge's claim
        # list -- a partial list (the judge skipped some sentences, or
        # most of its entries were malformed and dropped above) must
        # never be scored as if the missing sentences were implicitly
        # "supported". A sentence outside `claims` never counts toward
        # `score`'s denominator today, so an answer could pass as fully
        # grounded while the judge genuinely never looked at some of its
        # sentences at all. Incomplete coverage falls back to the regex
        # heuristic (itself a stricter, independent check over every
        # sentence) rather than trusting a verdict that isn't actually
        # complete.
        covered = {c.index for c in claims}
        if covered != set(range(len(sentences))):
            return _regex_fallback(sentences, n_sources)

        factual = [c for c in claims if c.is_factual_claim]
        if not factual:
            return GroundingResult(score=1.0, supported=True, unsupported_claims=[])

        supported_count = sum(1 for c in factual if c.supported)
        score = supported_count / len(factual)
        unsupported = [sentences[c.index] for c in factual if not c.supported]
        threshold = get_settings().grounding_support_threshold
        return GroundingResult(
            score=score, supported=score >= threshold, unsupported_claims=unsupported
        )
