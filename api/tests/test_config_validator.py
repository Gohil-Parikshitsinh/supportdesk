"""Pure unit tests (no DB) for app/services/config/validator.py."""

from app.services.config.validator import validate_yaml

VALID_YAML = """
tenant: kapda-co
tone: friendly, concise, Hinglish allowed
languages: [en, hi]
actions:
  get_order_status: { allowed: true }
  initiate_refund:
    allowed: true
    max_amount_inr: 2000
    requires: [order_delivered, within_days: 7]
  cancel_order: { allowed: false }
escalation:
  confidence_below: 0.6
  topics: [legal_threat, chargeback, harassment]
  on_user_request: true
retrieval:
  top_k: 8
  rerank_top_n: 4
  require_citation: true
"""


def test_valid_yaml_parses_with_no_errors() -> None:
    outcome = validate_yaml(
        VALID_YAML, known_tool_names={"get_order_status", "initiate_refund", "cancel_order"}
    )
    assert outcome.valid
    assert outcome.errors == []
    assert outcome.warnings == []
    assert outcome.parsed is not None
    assert outcome.parsed["tenant"] == "kapda-co"
    assert outcome.parsed["actions"]["initiate_refund"]["requires"] == [
        "order_delivered",
        {"within_days": 7},
    ]


def test_unknown_tool_name_is_a_warning_not_an_error() -> None:
    outcome = validate_yaml(VALID_YAML, known_tool_names=set())
    assert outcome.valid
    assert outcome.errors == []
    assert len(outcome.warnings) == 3
    assert {w.path for w in outcome.warnings} == {
        "actions.get_order_status",
        "actions.initiate_refund",
        "actions.cancel_order",
    }


def test_invalid_syntax_reports_a_line_number() -> None:
    bad_yaml = "tenant: kapda-co\n  bad indent: [oops\n"
    outcome = validate_yaml(bad_yaml)
    assert not outcome.valid
    assert len(outcome.errors) == 1
    assert outcome.errors[0].line is not None


def test_schema_violation_reports_path_and_line() -> None:
    bad_yaml = """
tenant: kapda-co
tone: friendly
languages: [en]
actions:
  initiate_refund:
    allowed: true
    max_amount_inr: -5
escalation:
  confidence_below: 0.6
"""
    outcome = validate_yaml(bad_yaml)
    assert not outcome.valid
    amount_errors = [
        e for e in outcome.errors if e.path == "actions.initiate_refund.max_amount_inr"
    ]
    assert len(amount_errors) == 1
    assert amount_errors[0].line == 8


def test_unknown_top_level_key_is_rejected() -> None:
    bad_yaml = VALID_YAML + "\nnot_a_real_field: true\n"
    outcome = validate_yaml(bad_yaml)
    assert not outcome.valid
    assert any(e.path == "not_a_real_field" for e in outcome.errors)


def test_rerank_top_n_greater_than_top_k_is_rejected() -> None:
    bad_yaml = """
tenant: kapda-co
tone: friendly
languages: [en]
escalation:
  confidence_below: 0.5
retrieval:
  top_k: 2
  rerank_top_n: 4
"""
    outcome = validate_yaml(bad_yaml)
    assert not outcome.valid
    assert any("rerank_top_n" in e.message for e in outcome.errors)
