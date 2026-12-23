"""Unit tests for eval/agent/judge.py's heuristic fallback judge (no
network, no app.* import -- see eval/agent/README.md)."""

from judge import judge_grounding


def test_factual_claim_with_no_sources_at_all_is_not_grounded() -> None:
    """Codex finding #11: a factual-sounding answer given with *zero*
    cited sources used to score as fully grounded (`has_sources=False`
    was treated as an automatic "supported" pass for every claim).
    Groundedness requires an actual citation trail -- with no sources at
    all, a claim can never be "supported"."""
    verdict = judge_grounding("Refunds are only available within 7 days of delivery.", [])
    assert verdict.total_claims == 1
    assert verdict.supported_claims == 0
    assert verdict.score == 0.0


def test_factual_claim_with_sources_but_no_citation_marker_is_not_grounded() -> None:
    verdict = judge_grounding(
        "Refunds are only available within 7 days of delivery.", ["Refund Policy, p.1"]
    )
    assert verdict.supported_claims == 0
    assert verdict.score == 0.0


def test_factual_claim_with_a_matching_citation_marker_is_grounded() -> None:
    verdict = judge_grounding(
        "Refunds are only available within 7 days of delivery [1].", ["Refund Policy, p.1"]
    )
    assert verdict.supported_claims == 1
    assert verdict.score == 1.0


def test_non_claim_text_with_no_sources_scores_perfectly_grounded() -> None:
    """A question/greeting/refusal has no factual claims at all -- that's
    trivially "grounded" (nothing asserted, nothing to support), unlike a
    factual claim with no sources."""
    verdict = judge_grounding("How can I help you today?", [])
    assert verdict.total_claims == 0
    assert verdict.score == 1.0
