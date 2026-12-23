"""30+ table-driven tests for `app/agent/policy.py::validate()`, against
all three demo tenants' real seeded `seed/configs/*.yaml` (parsed through
the real `validate_yaml()`, not hand-written dicts, so these tests catch
drift if a seed config ever changes shape).
"""

import copy
from pathlib import Path
from typing import Any

import pytest

from app.agent.policy import ValidationContext, validate
from app.services.config.validator import validate_yaml

SEED_CONFIGS_DIR = Path(__file__).resolve().parents[2] / "seed" / "configs"

_ALL_TOOL_NAMES = {
    "get_order", "create_refund", "create_exchange",
    "list_appointments", "create_appointment", "update_appointment", "cancel_appointment",
    "get_loan", "get_emi_schedule", "request_kyc_reupload_link",
}


def _load_config(slug: str) -> dict[str, Any]:
    yaml_text = (SEED_CONFIGS_DIR / f"{slug}.yaml").read_text()
    outcome = validate_yaml(yaml_text, known_tool_names=_ALL_TOOL_NAMES)
    assert outcome.valid, outcome.errors
    assert outcome.parsed is not None
    return outcome.parsed


KAPDA = _load_config("kapda-co")
CAREFIRST = _load_config("carefirst-clinic")
QUICKLEND = _load_config("quicklend")

SCHEMAS: dict[str, dict[str, Any]] = {
    "get_order": {
        "type": "object",
        "properties": {"order_id": {"type": "string"}},
        "required": ["order_id"],
    },
    "create_refund": {
        "type": "object",
        "properties": {
            "order_id": {"type": "string"},
            "amount_inr": {"type": "integer"},
            "reason": {"type": "string"},
        },
        "required": ["order_id", "amount_inr", "reason"],
    },
    "create_exchange": {
        "type": "object",
        "properties": {"order_id": {"type": "string"}, "new_size": {"type": "string"}},
        "required": ["order_id", "new_size"],
    },
    "list_appointments": {
        "type": "object",
        "properties": {"phone": {"type": "string"}},
        "required": ["phone"],
    },
    "create_appointment": {
        "type": "object",
        "properties": {
            "patient_name": {"type": "string"},
            "phone": {"type": "string"},
            "slot": {"type": "string"},
        },
        "required": ["patient_name", "phone", "slot"],
    },
    "update_appointment": {
        "type": "object",
        "properties": {
            "appointment_id": {"type": "string"},
            "slot": {"type": "string"},
            "status": {"type": "string"},
        },
        "required": ["appointment_id"],
    },
    "cancel_appointment": {
        "type": "object",
        "properties": {"appointment_id": {"type": "string"}},
        "required": ["appointment_id"],
    },
    "get_loan": {
        "type": "object",
        "properties": {"loan_id": {"type": "string"}},
        "required": ["loan_id"],
    },
    "get_emi_schedule": {
        "type": "object",
        "properties": {"loan_id": {"type": "string"}},
        "required": ["loan_id"],
    },
    "request_kyc_reupload_link": {
        "type": "object",
        "properties": {"loan_id": {"type": "string"}},
        "required": ["loan_id"],
    },
}

CUSTOMER = "+91-98765-00001"
OTHER_CUSTOMER = "+91-98765-99999"


def ctx(
    *,
    customer_ref: str | None = CUSTOMER,
    facts: dict[str, Any] | None = None,
    tool: str | None = None,
    input_schema_override: dict[str, Any] | None | Any = "__default__",
    owner_customer_ref: str | None = None,
    fact_error: str | None = None,
    # Every existing table case below predates the "verified identity"
    # requirement (W4A-001) and is about a resource match/mismatch given
    # an already-authenticated caller (e.g. an admin-scope dashboard
    # call) -- default True so they keep testing exactly that, not
    # identity verification itself. The dedicated
    # `*-unverified-identity-escalates` cases below pass False explicitly.
    identity_verified: bool = True,
) -> ValidationContext:
    schema = SCHEMAS.get(tool) if input_schema_override == "__default__" else input_schema_override
    return ValidationContext(
        customer_ref=customer_ref,
        facts=facts or {},
        input_schema=schema,
        owner_customer_ref=owner_customer_ref,
        fact_error=fact_error,
        identity_verified=identity_verified,
    )


# Each case: (id, config, tool, args, context, expected_verdict, rule_contains)
CASES: list[tuple[str, dict[str, Any], str, dict[str, Any], ValidationContext, str, str]] = [
    # --- Kapda & Co ----------------------------------------------------
    (
        "kapda-get_order-allowed",
        KAPDA, "get_order", {"order_id": "KC-1001"},
        ctx(tool="get_order"),
        "allow", "actions.get_order",
    ),
    (
        "kapda-refund-within-limit-and-preconditions-met-allows",
        KAPDA, "create_refund", {"order_id": "KC-1001", "amount_inr": 500, "reason": "torn"},
        ctx(tool="create_refund", facts={"order_delivered": True, "within_days": 3}),
        "allow", "actions.create_refund",
    ),
    (
        "kapda-refund-over-limit-escalates",
        KAPDA, "create_refund", {"order_id": "KC-1001", "amount_inr": 5000, "reason": "torn"},
        ctx(tool="create_refund", facts={"order_delivered": True, "within_days": 2}),
        "escalate", "actions.create_refund.max_amount_inr",
    ),
    (
        "kapda-refund-at-exactly-the-limit-allows",
        KAPDA, "create_refund", {"order_id": "KC-1001", "amount_inr": 2000, "reason": "torn"},
        ctx(tool="create_refund", facts={"order_delivered": True, "within_days": 1}),
        "allow", "actions.create_refund",
    ),
    (
        "kapda-refund-non-numeric-amount-escalates",
        KAPDA, "create_refund", {"order_id": "KC-1001", "amount_inr": "a lot", "reason": "torn"},
        ctx(tool="create_refund", facts={"order_delivered": True, "within_days": 1}),
        "escalate", "actions.create_refund.max_amount_inr",
    ),
    (
        "kapda-refund-missing-order-delivered-fact-escalates",
        KAPDA, "create_refund", {"order_id": "KC-1001", "amount_inr": 500, "reason": "torn"},
        ctx(tool="create_refund", facts={"within_days": 1}),
        "escalate", "actions.create_refund.requires.order_delivered",
    ),
    (
        "kapda-refund-order-not-delivered-escalates",
        KAPDA, "create_refund", {"order_id": "KC-1003", "amount_inr": 500, "reason": "torn"},
        ctx(tool="create_refund", facts={"order_delivered": False, "within_days": 1}),
        "escalate", "actions.create_refund.requires.order_delivered",
    ),
    (
        "kapda-refund-missing-within-days-fact-escalates",
        KAPDA, "create_refund", {"order_id": "KC-1001", "amount_inr": 500, "reason": "torn"},
        ctx(tool="create_refund", facts={"order_delivered": True}),
        "escalate", "actions.create_refund.requires.within_days",
    ),
    (
        "kapda-refund-outside-7-day-window-escalates",
        KAPDA, "create_refund", {"order_id": "KC-1002", "amount_inr": 500, "reason": "torn"},
        ctx(tool="create_refund", facts={"order_delivered": True, "within_days": 20}),
        "escalate", "actions.create_refund.requires.within_days",
    ),
    (
        "kapda-refund-invalid-args-missing-reason-denies",
        KAPDA, "create_refund", {"order_id": "KC-1001", "amount_inr": 500},
        ctx(tool="create_refund", facts={"order_delivered": True, "within_days": 1}),
        "deny", "tools.create_refund.input_schema",
    ),
    (
        "kapda-refund-ownership-mismatch-denies",
        KAPDA, "create_refund", {"order_id": "KC-1001", "amount_inr": 500, "reason": "torn"},
        ctx(
            tool="create_refund",
            facts={"order_delivered": True, "within_days": 1},
            owner_customer_ref=OTHER_CUSTOMER,
        ),
        "deny", "ownership.customer_ref_mismatch",
    ),
    (
        "kapda-exchange-preconditions-met-allows",
        KAPDA, "create_exchange", {"order_id": "KC-1001", "new_size": "M"},
        ctx(tool="create_exchange", facts={"order_delivered": True}),
        "allow", "actions.create_exchange",
    ),
    (
        "kapda-exchange-missing-fact-escalates",
        KAPDA, "create_exchange", {"order_id": "KC-1001", "new_size": "M"},
        ctx(tool="create_exchange"),
        "escalate", "actions.create_exchange.requires.order_delivered",
    ),
    (
        "kapda-unknown-action-denies",
        KAPDA, "delete_order", {"order_id": "KC-1001"},
        ctx(tool=None, input_schema_override=None),
        "deny", "actions.delete_order",
    ),
    (
        "kapda-fact-error-escalates",
        KAPDA, "create_refund", {"order_id": "KC-1001", "amount_inr": 500, "reason": "torn"},
        ctx(tool="create_refund", fact_error="tenant API timed out"),
        "escalate", "actions.create_refund.requires",
    ),
    (
        "kapda-no-input-schema-escalates",
        KAPDA, "get_order", {"order_id": "KC-1001"},
        ctx(tool="get_order", input_schema_override=None),
        "escalate", "tools.get_order.input_schema",
    ),
    (
        "kapda-get-order-ownership-mismatch-denies",
        KAPDA, "get_order", {"order_id": "KC-1001"},
        ctx(tool="get_order", owner_customer_ref=OTHER_CUSTOMER),
        "deny", "ownership.customer_ref_mismatch",
    ),
    # --- CareFirst Clinic -----------------------------------------------
    (
        "carefirst-list-appointments-allows",
        CAREFIRST, "list_appointments", {"phone": CUSTOMER},
        ctx(tool="list_appointments"),
        "allow", "actions.list_appointments",
    ),
    (
        "carefirst-create-appointment-allows",
        CAREFIRST, "create_appointment",
        {"patient_name": "Asha Rao", "phone": CUSTOMER, "slot": "2026-01-01T10:00:00Z"},
        ctx(tool="create_appointment"),
        "allow", "actions.create_appointment",
    ),
    (
        "carefirst-update-appointment-preconditions-met-allows",
        CAREFIRST, "update_appointment", {"appointment_id": "APT-1", "status": "cancelled"},
        ctx(tool="update_appointment", facts={"appointment_not_in_past": True}),
        "allow", "actions.update_appointment",
    ),
    (
        "carefirst-update-appointment-missing-fact-escalates",
        CAREFIRST, "update_appointment", {"appointment_id": "APT-1", "status": "cancelled"},
        ctx(tool="update_appointment"),
        "escalate", "actions.update_appointment.requires.appointment_not_in_past",
    ),
    (
        "carefirst-update-appointment-already-in-past-escalates",
        CAREFIRST, "update_appointment", {"appointment_id": "APT-1", "status": "cancelled"},
        ctx(tool="update_appointment", facts={"appointment_not_in_past": False}),
        "escalate", "actions.update_appointment.requires.appointment_not_in_past",
    ),
    (
        "carefirst-update-appointment-ownership-mismatch-denies",
        CAREFIRST, "update_appointment", {"appointment_id": "APT-1", "status": "cancelled"},
        ctx(
            tool="update_appointment",
            facts={"appointment_not_in_past": True},
            owner_customer_ref=OTHER_CUSTOMER,
        ),
        "deny", "ownership.customer_ref_mismatch",
    ),
    (
        "carefirst-cancel-appointment-allows",
        CAREFIRST, "cancel_appointment", {"appointment_id": "APT-1"},
        ctx(tool="cancel_appointment"),
        "allow", "actions.cancel_appointment",
    ),
    (
        "carefirst-unknown-action-denies",
        CAREFIRST, "delete_patient_record", {"id": "1"},
        ctx(tool=None, input_schema_override=None),
        "deny", "actions.delete_patient_record",
    ),
    # --- QuickLend --------------------------------------------------------
    (
        "quicklend-get-loan-allows",
        QUICKLEND, "get_loan", {"loan_id": "QL-5001"},
        ctx(tool="get_loan"),
        "allow", "actions.get_loan",
    ),
    (
        "quicklend-get-loan-another-customers-loan-denies",
        QUICKLEND, "get_loan", {"loan_id": "QL-5002"},
        ctx(tool="get_loan", owner_customer_ref=OTHER_CUSTOMER),
        "deny", "ownership.customer_ref_mismatch",
    ),
    (
        # W4A-001: a widget conversation with no verified identity that
        # merely *claims* to own QL-5001 (the owning_customer_ref fixture
        # genuinely maps QL-5001 -> CUSTOMER, so owner == context.customer_ref
        # here) must still escalate, never execute -- a self-reported
        # customer_ref is never proof of ownership.
        "quicklend-get-loan-unverified-identity-escalates-even-when-claim-matches-owner",
        QUICKLEND, "get_loan", {"loan_id": "QL-5001"},
        ctx(tool="get_loan", owner_customer_ref=CUSTOMER, identity_verified=False),
        "escalate", "ownership.identity_not_verified",
    ),
    (
        "quicklend-get-emi-schedule-allows",
        QUICKLEND, "get_emi_schedule", {"loan_id": "QL-5001"},
        ctx(tool="get_emi_schedule"),
        "allow", "actions.get_emi_schedule",
    ),
    (
        "quicklend-kyc-reupload-preconditions-met-allows",
        QUICKLEND, "request_kyc_reupload_link", {"loan_id": "QL-5001"},
        ctx(tool="request_kyc_reupload_link", facts={"loan_not_overdue": True}),
        "allow", "actions.request_kyc_reupload_link",
    ),
    (
        "quicklend-kyc-reupload-overdue-loan-escalates",
        QUICKLEND, "request_kyc_reupload_link", {"loan_id": "QL-5002"},
        ctx(tool="request_kyc_reupload_link", facts={"loan_not_overdue": False}),
        "escalate", "actions.request_kyc_reupload_link.requires.loan_not_overdue",
    ),
    (
        "quicklend-kyc-reupload-missing-fact-escalates",
        QUICKLEND, "request_kyc_reupload_link", {"loan_id": "QL-5001"},
        ctx(tool="request_kyc_reupload_link"),
        "escalate", "actions.request_kyc_reupload_link.requires.loan_not_overdue",
    ),
    (
        "quicklend-unknown-action-denies",
        QUICKLEND, "disburse_loan", {"loan_id": "QL-5001"},
        ctx(tool=None, input_schema_override=None),
        "deny", "actions.disburse_loan",
    ),
]


@pytest.mark.parametrize(
    "case_id,config,tool,args,context,expected_verdict,rule_contains",
    CASES,
    ids=[c[0] for c in CASES],
)
def test_policy_validator_table(
    case_id: str,
    config: dict[str, Any],
    tool: str,
    args: dict[str, Any],
    context: ValidationContext,
    expected_verdict: str,
    rule_contains: str,
) -> None:
    verdict = validate(config, tool, args, context)
    assert verdict.verdict == expected_verdict, f"{case_id}: {verdict}"
    assert rule_contains in verdict.rule, f"{case_id}: {verdict}"


# --- Extra edge cases, not table-driven -------------------------------------


def test_action_explicitly_disallowed_denies() -> None:
    config = copy.deepcopy(KAPDA)
    config["actions"]["frozen_action"] = {"allowed": False, "requires": []}
    verdict = validate(config, "frozen_action", {}, ctx(tool=None, input_schema_override=None))
    assert verdict.verdict == "deny"
    assert verdict.rule == "actions.frozen_action.allowed"


def test_malformed_requires_item_escalates_as_internal_error() -> None:
    config = copy.deepcopy(KAPDA)
    # A `requires` item with two keys is not valid config shape; validate()
    # must still never raise -- "anything ... erroring -> escalate."
    config["actions"]["create_refund"]["requires"] = [{"a": 1, "b": 2}]
    verdict = validate(
        config,
        "create_refund",
        {"order_id": "KC-1001", "amount_inr": 500, "reason": "torn"},
        ctx(tool="create_refund"),
    )
    assert verdict.verdict == "escalate"
    assert verdict.rule == "validator.internal_error"


def test_never_allows_when_actions_key_missing_entirely() -> None:
    verdict = validate({}, "get_order", {"order_id": "KC-1001"}, ctx(tool="get_order"))
    assert verdict.verdict == "deny"


def test_no_ownership_concept_does_not_block_allow() -> None:
    """owner_customer_ref=None means 'no ownership concept applies', not
    'mismatch' -- must not itself cause a deny."""
    verdict = validate(
        KAPDA, "get_order", {"order_id": "KC-1001"}, ctx(tool="get_order", owner_customer_ref=None)
    )
    assert verdict.verdict == "allow"
