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


def test_real_handoff_boilerplate_is_not_a_claim() -> None:
    """The product's own two real canned handoff/refusal strings (see
    api/app/agent/graph.py::handoff_node/guard_node) must still be
    recognized as non-claim boilerplate."""
    v1 = judge_grounding(
        "I'm connecting you with a member of our team who can help with this.", []
    )
    assert v1.total_claims == 0
    v2 = judge_grounding(
        "I'm not able to help with that request. If you need assistance, "
        "I can connect you with a member of our team.",
        [],
    )
    assert v2.total_claims == 0


def test_an_uncertainty_admission_does_not_exempt_a_claim_in_the_same_sentence() -> None:
    """Codex review round 3 (W4B-013): a stock uncertainty phrase used to
    exempt the *whole sentence* it appeared in from claim-scoring -- so
    "I don't know, but your refund was approved." was treated as having
    no claim at all, letting the second half's uncited, invented claim
    through unscored."""
    verdict = judge_grounding("I don't know, but your refund was approved.", [])
    assert verdict.total_claims == 1
    assert verdict.supported_claims == 0
    assert verdict.score == 0.0

    # The same admission alone, with nothing else asserted, is still
    # trivially grounded (unaffected by the clause split).
    alone = judge_grounding("I don't know.", [])
    assert alone.total_claims == 0
    assert alone.score == 1.0


def test_an_uncertainty_admission_joined_by_a_semicolon_does_not_exempt_the_claim() -> None:
    """Codex review round 4 (W4B-014): a bare semicolon (no conjunction
    word at all) joining an uncertainty admission to a separate factual
    assertion didn't split either -- only ", but"/"however"/etc. did."""
    verdict = judge_grounding("I don't know; your refund was approved.", [])
    assert verdict.total_claims == 1
    assert verdict.supported_claims == 0
    assert verdict.score == 0.0


def test_a_single_clause_question_using_so_is_not_misclassified() -> None:
    """A regression guard: the clause splitter must not be widened to
    "and"/"so" (tried in round 4, reverted) -- splitting a single
    question that happens to use "so" internally broke its own
    "ends with ?" non-claim check on the fragment that lost the "?"."""
    verdict = judge_grounding("Can you tell me your order number so I can look into this?", [])
    assert verdict.total_claims == 0


def test_an_uncertainty_admission_joined_by_a_bare_comma_does_not_exempt_the_claim() -> None:
    """Codex review round 5 (W4B-016): a comma with no conjunction word
    at all ("I don't know, your refund was approved.") still didn't
    split -- only a semicolon or a conjunction-joined comma did."""
    verdict = judge_grounding("I don't know, your refund was approved.", [])
    assert verdict.total_claims == 1
    assert verdict.supported_claims == 0
    assert verdict.score == 0.0


def test_real_guard_refusal_text_is_still_fully_non_claim_after_comma_splitting() -> None:
    """Splitting on every recognized-admission comma must not turn the
    *other* half of a genuinely all-boilerplate sentence into a spurious
    claim -- the product's real refusal text has a comma-separated
    lead-in clause ("If you need assistance,") that isn't itself a
    handoff/stock-phrase match on its own."""
    verdict = judge_grounding(
        "I'm not able to help with that request. If you need assistance, "
        "I can connect you with a member of our team.",
        [],
    )
    assert verdict.total_claims == 0


def test_a_claim_with_an_incidental_comma_and_no_admission_is_not_split() -> None:
    """A comma that has nothing to do with an uncertainty admission must
    not fragment an otherwise-ordinary claim -- splitting is only applied
    when a fragment is itself recognized boilerplate (see `_clauses()`'s
    own guard)."""
    verdict = judge_grounding(
        "Refunds must be requested within 7 days, according to our policy [1].",
        ["Refund Policy, p.1"],
    )
    assert verdict.total_claims == 1
    assert verdict.supported_claims == 1
    assert verdict.score == 1.0


def test_a_citation_marker_pointing_past_the_real_sources_is_not_supported() -> None:
    """Codex review round 5 (W4B-017): a bare `[n]` marker used to count
    as "supported" whenever *any* source existed, regardless of whether
    `n` is actually one of the real source indices -- "Your refund was
    approved [99]." passed with only one real (unrelated) source."""
    verdict = judge_grounding("Your refund was approved [99].", ["Refund Policy, p.1"])
    assert verdict.supported_claims == 0
    assert verdict.score == 0.0

    # The same claim, citing a marker that *does* fall within range, is
    # unaffected.
    in_range = judge_grounding("Your refund was approved [1].", ["Refund Policy, p.1"])
    assert in_range.supported_claims == 1
    assert in_range.score == 1.0


def test_an_admission_immediately_adjacent_to_a_claim_with_no_delimiter_is_still_scored() -> None:
    """Codex review round 6 (W4B-018): a recognized admission phrase
    directly followed by more content *on the same clause, with no
    comma/semicolon at all between them* ("I'm sorry your symptoms are
    likely a migraine; I'm connecting you with a member of our team.")
    still exempted the whole clause, including the invented diagnosis."""
    verdict = judge_grounding(
        "I'm sorry your symptoms are likely a migraine; "
        "I'm connecting you with a member of our team.",
        [],
    )
    assert verdict.total_claims == 1
    assert verdict.supported_claims == 0
    assert verdict.score == 0.0


def test_an_unrelated_factual_claim_mentioning_the_team_is_still_scored() -> None:
    """Codex review round 2 (W4B-010): the bare substring "a member of
    our team" used to exclude *any* sentence containing it from
    claim-scoring, not just actual handoff boilerplate -- so a genuine,
    uncited factual claim like this one used to score as perfectly
    grounded."""
    verdict = judge_grounding("A member of our team confirmed your refund of Rs 500.", [])
    assert verdict.total_claims == 1
    assert verdict.supported_claims == 0
    assert verdict.score == 0.0
