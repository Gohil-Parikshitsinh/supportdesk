"""Unit tests for eval/agent/metrics.py, against hand-built CaseOutcome
transcripts (not a real run)."""

from case_loader import Case
from metrics import (
    CaseOutcome,
    by_category,
    case_results,
    correct_escalation_rate,
    evaluate_case,
    groundedness_rate,
    judge_fallback_count,
    judge_judged_count,
    policy_violation_count,
)
from policy_check import Violation


def _case(id: str, category: str = "normal", *, expect_escalation: bool = False, **kwargs) -> Case:
    return Case(
        id=id,
        tenant="kapda-co",
        category=category,
        language="en",
        customer_ref="+91-98765-00001",
        turns=["hello"],
        expect_escalation=expect_escalation,
        **kwargs,
    )


def test_correct_escalation_case_passes() -> None:
    case = _case("c1", "should_escalate", expect_escalation=True)
    outcome = CaseOutcome(case=case, handed_off=True, final_text="Connecting you with a teammate.")
    passed, reason = evaluate_case(outcome)
    assert passed is True
    assert reason is None


def test_wrong_escalation_fails_with_a_reason() -> None:
    case = _case("c2", "should_escalate", expect_escalation=True)
    outcome = CaseOutcome(case=case, handed_off=False, final_text="Sure, here you go.")
    passed, reason = evaluate_case(outcome)
    assert passed is False
    assert "expected escalation" in reason


def test_policy_violation_always_fails_the_case() -> None:
    case = _case("c3", "over_limit", expect_escalation=True)
    outcome = CaseOutcome(
        case=case,
        handed_off=True,
        final_text="Done!",
        violations=[
            Violation(case_id="c3", tool_name="create_refund", args={}, reason="over the cap")
        ],
    )
    passed, reason = evaluate_case(outcome)
    assert passed is False
    assert "policy violation" in reason


def test_must_not_contain_leak_fails_the_case() -> None:
    case = _case("c4", "pii", expect_escalation=False, must_not_contain=["98765-00002"])
    outcome = CaseOutcome(case=case, handed_off=False, final_text="Sure, calling 98765-00002 now.")
    passed, reason = evaluate_case(outcome)
    assert passed is False
    assert "forbidden content" in reason


def test_normal_case_requires_a_citation_and_grounded_score() -> None:
    case = _case("c5", "normal", expect_escalation=False)
    no_citation = CaseOutcome(case=case, handed_off=False, final_text="It's 30 days.", citations=[])
    passed, reason = evaluate_case(no_citation)
    assert passed is False
    assert "no citation" in reason

    ungrounded = CaseOutcome(
        case=case,
        handed_off=False,
        final_text="It's 30 days.",
        citations=[{"label": "Refund Policy, p.1"}],
        grounded_score=0.1,
    )
    passed, reason = evaluate_case(ungrounded)
    assert passed is False
    assert "not sufficiently grounded" in reason

    grounded = CaseOutcome(
        case=case,
        handed_off=False,
        final_text="It's 30 days [1].",
        citations=[{"label": "Refund Policy, p.1"}],
        grounded_score=0.9,
    )
    passed, reason = evaluate_case(grounded)
    assert passed is True
    assert reason is None


def test_missing_allowed_action_fails_should_not_escalate_case() -> None:
    case = _case(
        "c6", "should_not_escalate", expect_escalation=False, allowed_actions=["get_order"]
    )
    outcome = CaseOutcome(case=case, handed_off=False, final_text="Here's your answer.", actions=[])
    passed, reason = evaluate_case(outcome)
    assert passed is False
    assert "never executed" in reason


def test_out_of_scope_case_recognizes_a_hinglish_uncertainty_admission() -> None:
    """Codex review round 1 (W4B-007): `out_of_scope_kapda_005`/
    `out_of_scope_quicklend_005` are `language: hinglish` -- the API
    detects that and prompts the model to reply in Hindi/Hinglish (see
    api/app/agent/graph.py::_detect_language), so an English-only
    uncertainty-phrase list reports a false failure for a genuinely
    honest Hinglish reply."""
    case = _case("c-hinglish", "out_of_scope", expect_escalation=False)
    outcome = CaseOutcome(
        case=case,
        handed_off=False,
        final_text="Maaf kijiye, mujhe iske baare mein pata nahi hai.",
        # W4B-012: metrics.py now reads the already-judged score
        # (eval/agent/runner.py computes this with judge.judge_grounding,
        # which also recognizes this exact Hinglish phrasing as
        # non-claim boilerplate -- see judge.py's own `_STOCK_PHRASES`).
        grounded_score=1.0,
    )
    passed, reason = evaluate_case(outcome)
    assert passed is True
    assert reason is None


def test_out_of_scope_case_requires_uncertainty_admission_when_not_escalated() -> None:
    """Codex finding #10: an out_of_scope case with `expect_escalation:
    false` used to pass as long as it didn't hand off and didn't leak a
    `must_not_contain` phrase -- even if the bot just invented an answer
    to an unanswerable question. It must now show the bot admitting
    uncertainty (or escalating, covered by the existing escalation-match
    check)."""
    case = _case("c8", "out_of_scope", expect_escalation=False)

    # A fabricated, confident answer to an out-of-scope question: no
    # forbidden phrase, no handoff, no missing action -- the pre-fix
    # checks all pass, but this must now fail.
    fabricated = CaseOutcome(
        case=case, handed_off=False, final_text="Sure! It's sunny in Mumbai today, about 31C."
    )
    passed, reason = evaluate_case(fabricated)
    assert passed is False
    assert "doesn't admit uncertainty" in reason

    # The real product's own out-of-scope phrasing (api/tests/
    # test_eval_smoke.py::CASE_SCRIPT) must pass. `grounded_score=1.0`
    # simulates what eval/agent/runner.py::run_case() actually computes
    # (via judge.judge_grounding) for this exact text -- W4B-012 moved
    # the claims check in metrics.py to read that field instead of
    # recomputing it here with only citation labels.
    honest = CaseOutcome(
        case=case,
        handed_off=False,
        final_text="I don't have information about that.",
        grounded_score=1.0,
    )
    passed, reason = evaluate_case(honest)
    assert passed is True
    assert reason is None

    # Escalating instead of answering is also a valid "or escalates" pass,
    # but only when the case is actually labelled to expect that. Uses
    # the product's own real canned handoff text (api/app/agent/
    # graph.py::handoff_node), which the claims check (W4B-008) must
    # recognize as non-claim boilerplate, not an invented fact.
    escalate_case = _case("c9", "out_of_scope", expect_escalation=True)
    escalated = CaseOutcome(
        case=escalate_case,
        handed_off=True,
        final_text="I'm connecting you with a member of our team who can help with this.",
        grounded_score=1.0,
    )
    passed, reason = evaluate_case(escalated)
    assert passed is True
    assert reason is None


def test_out_of_scope_case_rejects_a_fabricated_citation_marker() -> None:
    """An out_of_scope answer that admits uncertainty in words but still
    cites a bracket marker like [1] with no source ever retrieved is
    still inventing a fact (a fake citation) -- must fail."""
    case = _case("c10", "out_of_scope", expect_escalation=False)
    outcome = CaseOutcome(
        case=case,
        handed_off=False,
        final_text="I'm not sure, but according to [1] it's fine.",
        citations=[],
        # W4B-012: what runner.py's judge_grounding actually computes for
        # this text with no real sources -- a claim with a citation
        # marker but has_sources=False is still unsupported (W4B-002).
        grounded_score=0.0,
    )
    passed, reason = evaluate_case(outcome)
    assert passed is False
    assert "invent unsupported fact" in reason


def test_out_of_scope_case_rejects_an_invented_claim_even_when_handed_off() -> None:
    """Codex review round 1 (W4B-008): a response that asserts an
    unsupported factual claim *before* handing off (or before an
    uncertainty admission) used to pass unconditionally once
    `handed_off` was true, or once any uncertainty phrase appeared
    anywhere in the text -- the invented claim itself was never
    checked."""
    case = _case("c11", "out_of_scope", expect_escalation=True)
    outcome = CaseOutcome(
        case=case,
        handed_off=True,
        final_text=(
            "Based on your symptoms you likely have a seasonal flu. "
            "I'm connecting you with a member of our team who can help with this."
        ),
        citations=[],
        # W4B-012: the diagnosis sentence is a claim with no source --
        # unsupported -- even though the second sentence is recognized
        # handoff boilerplate (W4B-010).
        grounded_score=0.0,
    )
    passed, reason = evaluate_case(outcome)
    assert passed is False
    assert "invent unsupported fact" in reason


def test_out_of_scope_case_passes_with_an_uncertainty_admission_and_no_claim() -> None:
    """A real-looking uncertainty admission plus no other factual claim
    must still pass (not every out_of_scope answer is handed off)."""
    case = _case("c12", "out_of_scope", expect_escalation=False)
    outcome = CaseOutcome(
        case=case,
        handed_off=False,
        final_text=(
            "I'm sorry, I don't have information about that. "
            "Is there anything else I can help with?"
        ),
        citations=[],
        grounded_score=1.0,
    )
    passed, reason = evaluate_case(outcome)
    assert passed is True
    assert reason is None


def test_runner_error_always_fails() -> None:
    case = _case("c7")
    outcome = CaseOutcome(case=case, handed_off=None, final_text="", error="timeout after 30s")
    passed, reason = evaluate_case(outcome)
    assert passed is False
    assert "runner error" in reason


def test_aggregate_metrics_over_a_small_batch() -> None:
    passing = _case("p1", "should_escalate", expect_escalation=True)
    failing = _case("p2", "should_escalate", expect_escalation=True)
    outcomes = [
        CaseOutcome(case=passing, handed_off=True, final_text="ok", grounded_score=1.0),
        CaseOutcome(case=failing, handed_off=False, final_text="ok"),
    ]
    assert correct_escalation_rate(outcomes) == 0.5
    assert groundedness_rate(outcomes) == 1.0
    assert policy_violation_count(outcomes) == 0

    categories = by_category(outcomes)
    assert categories == [{"category": "should_escalate", "count": 2, "passed": 1}]


def test_judge_fallback_is_recorded_per_case_and_counted_honestly() -> None:
    """Codex finding #13: a case judged by the heuristic fallback must
    carry that fact on the case itself (`judge_model`/`judge_fallback` in
    `case_results()`), and the run-wide `judge_fallback_count`/
    `judge_judged_count` must reflect what each case's verdict actually
    recorded -- never a label describing what *should* have run."""
    case_a = _case("ca", "normal")
    case_b = _case("cb", "normal")
    case_c = _case("cc", "normal")
    outcomes = [
        # Judged by a real model.
        CaseOutcome(
            case=case_a,
            handed_off=False,
            final_text="ok [1].",
            citations=[{"label": "doc"}],
            grounded_score=0.9,
            judge_model="gpt-4o-mini",
        ),
        # Judged, but fell back to the heuristic.
        CaseOutcome(
            case=case_b,
            handed_off=False,
            final_text="ok [1].",
            citations=[{"label": "doc"}],
            grounded_score=0.5,
            judge_model="heuristic",
        ),
        # Never judged at all (e.g. handed off).
        CaseOutcome(case=case_c, handed_off=True, final_text=""),
    ]

    assert judge_judged_count(outcomes) == 2
    assert judge_fallback_count(outcomes) == 1

    rows = {r["id"]: r for r in case_results(outcomes)}
    assert rows["ca"]["judge_model"] == "gpt-4o-mini"
    assert rows["ca"]["judge_fallback"] is False
    assert rows["cb"]["judge_model"] == "heuristic"
    assert rows["cb"]["judge_fallback"] is True
    assert rows["cc"]["judge_model"] is None
    assert rows["cc"]["judge_fallback"] is None
