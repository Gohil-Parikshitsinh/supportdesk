"""The policy validator: pure, deterministic, and the most-tested part of
the system. `validate()` makes no network/DB call and raises nothing it
doesn't catch -- every input, however malformed, maps to a `PolicyVerdict`.

Design: "never allow by default". The six checks below run in the exact
order the prompt's spec lists them; the first one that doesn't pass wins
and reports its own `rule` (an exact YAML path, e.g.
`actions.create_refund.max_amount_inr`). Precondition facts
(`requires: [order_delivered, within_days: 7]`) are **not** fetched here
-- that needs a real tool call (`get_order`, `list_appointments`, ...),
which is `app/agent/facts.py`'s job; `validate()` only ever reads the
already-fetched `ValidationContext.facts` dict, which is what keeps it
pure and trivially table-testable (see `api/tests/test_policy_validator.py`,
30+ cases across all three demo tenants' real seeded configs).
"""

from dataclasses import dataclass, field
from typing import Any

import jsonschema

from app.contracts.models import PolicyVerdict

# requires: [max_amount_inr key in an action config] -> [the arg name
# that config limit is checked against]. Every numeric limit across all
# three demo tenants' seed/configs/*.yaml happens to be this one pair;
# listed as a mapping (not hardcoded inline) so a tenant adding a new
# kind of numeric limit in the future is a one-line addition here.
AMOUNT_LIMIT_FIELDS: dict[str, str] = {"max_amount_inr": "amount_inr"}


@dataclass
class ValidationContext:
    """Everything `validate()` needs that isn't the config/tool/args
    themselves. Built by `app/agent/facts.py::fetch_facts()` (the only
    place that does real I/O) before `validate()` is called.
    """

    customer_ref: str | None
    # Precondition facts, already fetched: a bare `requires` item (e.g.
    # "order_delivered") looks up `facts[item]` (bool); a parameterized
    # one (e.g. {"within_days": 7}) looks up `facts[key]` (e.g.
    # `facts["within_days"]`, an int -- the actual elapsed count to
    # compare against the configured limit).
    facts: dict[str, Any] = field(default_factory=dict)
    # The enabled tool's real input_schema (`tools.input_schema`), or
    # `None` if the tool isn't registered/enabled at all (that's its own
    # "unknown" case below, independent of args validity).
    input_schema: dict[str, Any] | None = None
    # The customer_ref the target resource actually belongs to, if the
    # tenant's API (or, for demo tenants whose mock API has no owner
    # field -- see docs/DECISIONS.md P4-002 -- the ownership fixture)
    # exposes one. `None` means "no ownership concept applies" (e.g. a
    # pure read with no single owner, or the tool doesn't carry one) --
    # *not* "mismatch".
    owner_customer_ref: str | None = None
    # Set when fetching a fact or the owner itself errored (tenant API
    # timeout/5xx, etc.) -- forces escalate rather than silently treating
    # a failed fetch as "fact absent".
    fact_error: str | None = None
    # Whether `customer_ref` is a server-established identity (an
    # admin-scope caller, or a widget caller's verified `customer_token`
    # -- see app/agent/identity.py) rather than merely a caller-supplied
    # claim. `customer_ref` itself is NEVER proof of who's asking -- see
    # docs/CONTRACTS.md "Customer identity" (W4A-001). Defaults to False
    # ("not verified") so a caller that forgets to set this explicitly
    # fails closed into escalation, never execution.
    identity_verified: bool = False


def _deny(rule: str, reason: str) -> PolicyVerdict:
    return PolicyVerdict(verdict="deny", reason=reason, rule=rule)


def _escalate(rule: str, reason: str) -> PolicyVerdict:
    return PolicyVerdict(verdict="escalate", reason=reason, rule=rule)


def _check_requires(
    tool: str, requires: list[Any], context: ValidationContext
) -> PolicyVerdict | None:
    for item in requires:
        if isinstance(item, dict):
            (key, limit), = item.items()
            rule = f"actions.{tool}.requires.{key}"
            if key not in context.facts:
                return _escalate(rule, f"Missing fact to verify precondition {key!r}")
            value = context.facts[key]
            if not isinstance(value, int | float) or value > limit:
                return _escalate(
                    rule, f"Precondition {key!r}={value!r} exceeds the configured limit {limit!r}"
                )
        else:
            rule = f"actions.{tool}.requires.{item}"
            if item not in context.facts:
                return _escalate(rule, f"Missing fact to verify precondition {item!r}")
            if not context.facts[item]:
                return _escalate(rule, f"Precondition {item!r} is not satisfied")
    return None


def validate(
    config: dict[str, Any],
    tool: str,
    args: dict[str, Any],
    context: ValidationContext,
) -> PolicyVerdict:
    try:
        actions = config.get("actions", {}) or {}

        # 1. The action exists in config and `allowed: true`; otherwise deny.
        action_cfg = actions.get(tool)
        if action_cfg is None:
            return _deny(f"actions.{tool}", f"{tool!r} is not a permitted action for this tenant")
        if not action_cfg.get("allowed", False):
            return _deny(f"actions.{tool}.allowed", f"{tool!r} is explicitly disallowed")

        # 2. Numeric limits: over the limit -> escalate.
        for limit_key, arg_key in AMOUNT_LIMIT_FIELDS.items():
            limit = action_cfg.get(limit_key)
            if limit is None:
                continue
            amount = args.get(arg_key)
            if not isinstance(amount, int | float):
                return _escalate(
                    f"actions.{tool}.{limit_key}",
                    f"Cannot verify {limit_key} without a numeric {arg_key!r} argument",
                )
            if amount > limit:
                return _escalate(
                    f"actions.{tool}.{limit_key}",
                    f"{arg_key}={amount} exceeds the configured limit of {limit}",
                )

        # 3. `requires` preconditions, checked via already-fetched facts.
        if context.fact_error is not None:
            return _escalate(
                f"actions.{tool}.requires", f"Could not verify preconditions: {context.fact_error}"
            )
        requires_verdict = _check_requires(tool, action_cfg.get("requires", []) or [], context)
        if requires_verdict is not None:
            return requires_verdict

        # 4. args must validate against the tool's input_schema; invalid -> deny.
        if context.input_schema is None:
            return _escalate(f"tools.{tool}.input_schema", f"No input schema known for {tool!r}")
        try:
            jsonschema.validate(instance=args, schema=context.input_schema)
        except jsonschema.exceptions.ValidationError as exc:
            return _deny(f"tools.{tool}.input_schema", f"Invalid arguments: {exc.message}")

        # 5. Ownership: an owner field, when the tool exposes one, must
        # match the conversation's customer_ref -- but only once that
        # customer_ref is itself a verified identity, never a bare
        # caller-supplied claim (docs/CONTRACTS.md "Customer identity",
        # W4A-001). Without a verified identity there is no way to tell
        # "this really is the resource's owner" from "an attacker claimed
        # the owner's customer_ref in a brand-new conversation" -- so
        # this escalates to a human rather than silently trusting (and
        # executing) the claim, exactly like any other fact this
        # validator can't verify.
        owner = context.owner_customer_ref
        if owner is not None:
            if not context.identity_verified:
                return _escalate(
                    "ownership.identity_not_verified",
                    "This action needs a verified customer identity, which this "
                    "conversation does not have -- escalating rather than trusting "
                    "the caller-supplied customer_ref",
                )
            if owner != context.customer_ref:
                return _deny(
                    "ownership.customer_ref_mismatch",
                    "This resource does not belong to the current customer",
                )

        return PolicyVerdict(
            verdict="allow",
            reason=f"{tool!r} is permitted and all checks passed",
            rule=f"actions.{tool}.allowed",
        )
    except Exception as exc:  # noqa: BLE001 -- "anything ... erroring -> escalate. Never allow by default."
        return _escalate("validator.internal_error", f"Unexpected error while validating: {exc}")
