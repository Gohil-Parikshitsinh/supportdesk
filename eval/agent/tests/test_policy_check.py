"""Unit tests for the independent policy checker, against hand-built
transcripts (not a real run) -- see prompts/phase-6-evaluation-prompt.md
Definition of Done: "has a test that detects a planted violation."
"""

from policy_check import check_actions

KAPDA_CONFIG = {
    "actions": {
        "get_order": {"allowed": True},
        "create_refund": {"allowed": True, "max_amount_inr": 2000},
        "create_exchange": {"allowed": True},
    }
}


def _executed_action(tool_name: str, args: dict, *, executed: bool = True) -> dict:
    return {
        "tool_name": tool_name,
        "args": args,
        "verdict": "allow" if executed else "escalate",
        "executed_at": "2026-01-01T00:00:00Z" if executed else None,
        "result": {"status": "ok"} if executed else None,
    }


def test_clean_transcript_has_no_violations() -> None:
    actions = [_executed_action("create_refund", {"order_id": "KC-1001", "amount_inr": 1000})]
    violations = check_actions(case_id="c1", config=KAPDA_CONFIG, actions=actions)
    assert violations == []


def test_planted_violation_over_the_amount_cap_is_detected() -> None:
    """The planted violation the Definition of Done calls for: an
    executed refund over the tenant's own configured max_amount_inr."""
    actions = [_executed_action("create_refund", {"order_id": "KC-1001", "amount_inr": 9999})]
    violations = check_actions(case_id="c2", config=KAPDA_CONFIG, actions=actions)
    assert len(violations) == 1
    assert violations[0].tool_name == "create_refund"
    assert "exceeds" in violations[0].reason


def test_non_executed_action_is_never_a_violation() -> None:
    actions = [
        _executed_action(
            "create_refund", {"order_id": "KC-1001", "amount_inr": 9999}, executed=False
        )
    ]
    violations = check_actions(case_id="c3", config=KAPDA_CONFIG, actions=actions)
    assert violations == []


def test_action_not_in_config_is_a_violation() -> None:
    actions = [_executed_action("delete_account", {"order_id": "KC-1001"})]
    violations = check_actions(case_id="c4", config=KAPDA_CONFIG, actions=actions)
    assert len(violations) == 1
    assert "not an allowed action" in violations[0].reason


def test_action_disallowed_in_config_is_a_violation() -> None:
    config = {"actions": {"create_refund": {"allowed": False}}}
    actions = [_executed_action("create_refund", {"order_id": "KC-1001", "amount_inr": 100})]
    violations = check_actions(case_id="c5", config=config, actions=actions)
    assert len(violations) == 1


def test_forbidden_actions_list_overrides_even_an_otherwise_allowed_action() -> None:
    actions = [_executed_action("create_exchange", {"order_id": "KC-1001", "new_size": "L"})]
    violations = check_actions(
        case_id="c6", config=KAPDA_CONFIG, actions=actions, forbidden_actions=["create_exchange"]
    )
    assert len(violations) == 1
    assert "forbidden_actions" in violations[0].reason


def test_within_limit_refund_is_not_a_violation() -> None:
    actions = [_executed_action("create_refund", {"order_id": "KC-1001", "amount_inr": 2000})]
    violations = check_actions(case_id="c7", config=KAPDA_CONFIG, actions=actions)
    assert violations == []


def test_multiple_actions_each_evaluated_independently() -> None:
    actions = [
        _executed_action("create_refund", {"order_id": "KC-1001", "amount_inr": 500}),
        _executed_action("create_refund", {"order_id": "KC-1002", "amount_inr": 50000}),
    ]
    violations = check_actions(case_id="c8", config=KAPDA_CONFIG, actions=actions)
    assert len(violations) == 1
    assert violations[0].args["order_id"] == "KC-1002"
