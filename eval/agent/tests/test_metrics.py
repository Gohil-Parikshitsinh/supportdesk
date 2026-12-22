"""Unit tests for eval/agent/metrics.py, against hand-built CaseOutcome
transcripts (not a real run)."""

from case_loader import Case
from metrics import (
    CaseOutcome,
    by_category,
    correct_escalation_rate,
    evaluate_case,
    groundedness_rate,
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
