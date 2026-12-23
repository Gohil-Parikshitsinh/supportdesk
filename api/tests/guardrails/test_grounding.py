"""`GroundingJudge` -- scripted entirely with `FakeLLM` (no real LLM, per
the prompt's own Guardrails & Fallbacks rule), including the regex
fallback for a missing/malformed judge response.
"""

import re

from app.contracts.testing import FakeLLM, FakeLLMRule
from app.guardrails.grounding import GROUNDING_SCHEMA, GroundingJudge

_GROUND_MARKER = re.compile(r"\[\[GROUND\]\]")


async def test_no_sources_is_trivially_fully_grounded() -> None:
    judge = GroundingJudge(FakeLLM())
    result = await judge.check("Hey there, how can I help today?", [])
    assert result.score == 1.0
    assert result.supported is True


async def test_judge_marks_unsupported_factual_claim() -> None:
    llm = FakeLLM(
        rules=[
            FakeLLMRule(
                pattern=_GROUND_MARKER,
                parsed={
                    "claims": [
                        {"index": 0, "is_factual_claim": True, "supported": True},
                        {"index": 1, "is_factual_claim": True, "supported": False},
                    ]
                },
            )
        ]
    )
    judge = GroundingJudge(llm)
    answer = "Refunds are processed within 7 days [1]. The sky is blue."
    result = await judge.check(answer, ["Refund Policy"])
    assert result.score == 0.5
    assert result.unsupported_claims == ["The sky is blue."]
    assert result.supported is False  # 0.5 < default grounding_support_threshold (0.6)


async def test_judge_ignores_non_factual_claims_entirely() -> None:
    llm = FakeLLM(
        rules=[
            FakeLLMRule(
                pattern=_GROUND_MARKER,
                parsed={
                    "claims": [
                        {"index": 0, "is_factual_claim": False, "supported": False},
                        {"index": 1, "is_factual_claim": True, "supported": True},
                    ]
                },
            )
        ]
    )
    judge = GroundingJudge(llm)
    answer = "Thanks for reaching out! Refunds are processed within 7 days [1]."
    result = await judge.check(answer, ["Refund Policy"])
    assert result.score == 1.0
    assert result.supported is True
    assert result.unsupported_claims == []


async def test_partial_claim_list_falls_back_rather_than_passing_uncovered_sentences() -> None:
    """W4A-009: the judge's `claims` list must cover *every* sentence --
    a partial list (here: the judge only returned a verdict for sentence
    0, silently skipping sentences 1 and 2) must never be scored as if
    the missing sentences were implicitly "supported". Pre-fix, `score`
    was computed only over the claims actually returned (1/1 = 1.0 here,
    `supported=True`) even though two whole sentences were never
    evaluated at all; the fix falls back to the independent regex
    heuristic instead of trusting an incomplete verdict."""
    llm = FakeLLM(
        rules=[
            FakeLLMRule(
                pattern=_GROUND_MARKER,
                parsed={
                    "claims": [
                        {"index": 0, "is_factual_claim": True, "supported": True},
                        # Sentences 1 and 2 are never mentioned at all.
                    ]
                },
            )
        ]
    )
    judge = GroundingJudge(llm)
    answer = (
        "Refunds are processed within 7 days [1]. The sky is blue. "
        "Also the sky is green."
    )
    result = await judge.check(answer, ["Refund Policy"])
    assert result.supported is False
    assert "The sky is blue." in result.unsupported_claims
    assert "Also the sky is green." in result.unsupported_claims


async def test_malformed_judge_response_falls_back_to_citation_marker_regex() -> None:
    llm = FakeLLM()  # default rule's parsed has no "claims" key at all
    judge = GroundingJudge(llm)
    answer = "Refunds are processed within 7 days [1]. I also think the sky is blue."
    result = await judge.check(answer, ["source-a"])
    assert result.score == 0.5
    assert result.unsupported_claims == ["I also think the sky is blue."]


async def test_llm_call_failure_falls_back_to_citation_marker_regex() -> None:
    class _ExplodingLLM:
        async def complete(self, *args: object, **kwargs: object) -> object:
            raise RuntimeError("simulated outage")

    judge = GroundingJudge(_ExplodingLLM())  # type: ignore[arg-type]
    answer = "You should get a full refund right away."
    result = await judge.check(answer, ["source-a"])
    assert result.score == 0.0
    assert result.supported is False


def test_grounding_schema_requires_claims_array() -> None:
    assert GROUNDING_SCHEMA["required"] == ["claims"]
