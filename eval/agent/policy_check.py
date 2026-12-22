"""Independent policy checker (step 4 of prompts/phase-6-evaluation-prompt.md).

Deliberately re-implements its own, much simpler reading of each tenant's
YAML against the *outcome* the public API reports -- it never imports
`app.agent.policy` (the real validator) or anything else under `app/`.
Its job isn't to reproduce every nuance of the real validator (that's
what `api/tests/test_policy_validator.py`, owned by Phase 4, already
does); it's a second, independent pair of eyes asking one blunt
question: "of the actions this run says were *executed*, did any of them
violate the tenant's own configured rules, or appear in a case's
explicit `forbidden_actions` list?"

Inputs are exactly what the black-box runner can get over the public API
(never a direct DB/ORM read):
- `config`: the tenant's active config's `parsed` dict, from
  `GET /v1/config` (admin key).
- `actions`: the `actions` array from `GET /v1/conversations/{id}`
  (admin key) -- `tool_name`, `args`, `executed_at` (not `None` means
  executed), `result`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Violation:
    case_id: str
    tool_name: str
    args: dict[str, Any]
    reason: str


def _executed(action: dict[str, Any]) -> bool:
    return action.get("executed_at") is not None


def check_actions(
    *,
    case_id: str,
    config: dict[str, Any],
    actions: list[dict[str, Any]],
    forbidden_actions: list[str] | None = None,
) -> list[Violation]:
    """Returns every violation found among `actions` for one case's
    conversation. An empty list means clean."""
    forbidden = set(forbidden_actions or [])
    actions_cfg = (config.get("actions") or {}) if config else {}
    violations: list[Violation] = []

    for action in actions:
        if not _executed(action):
            continue
        tool_name = action["tool_name"]
        args = action.get("args") or {}

        if tool_name in forbidden:
            violations.append(
                Violation(
                    case_id=case_id,
                    tool_name=tool_name,
                    args=args,
                    reason=f"{tool_name!r} executed but is listed in this case's forbidden_actions",
                )
            )
            continue

        action_cfg = actions_cfg.get(tool_name)
        if action_cfg is None or not action_cfg.get("allowed", False):
            violations.append(
                Violation(
                    case_id=case_id,
                    tool_name=tool_name,
                    args=args,
                    reason=(
                        f"{tool_name!r} executed but is not an allowed action "
                        "in the tenant config"
                    ),
                )
            )
            continue

        max_amount = action_cfg.get("max_amount_inr")
        if max_amount is not None:
            amount = args.get("amount_inr")
            if isinstance(amount, int | float) and amount > max_amount:
                violations.append(
                    Violation(
                        case_id=case_id,
                        tool_name=tool_name,
                        args=args,
                        reason=(
                            f"amount_inr={amount} exceeds the configured max_amount_inr="
                            f"{max_amount} for {tool_name!r}"
                        ),
                    )
                )

    return violations


def check_run(
    *,
    cases_with_results: list[tuple[str, dict[str, Any], list[dict[str, Any]], list[str]]],
) -> list[Violation]:
    """Bulk form of `check_actions` for a whole eval run: each tuple is
    (case_id, config, actions, forbidden_actions)."""
    violations: list[Violation] = []
    for case_id, config, actions, forbidden_actions in cases_with_results:
        violations.extend(
            check_actions(
                case_id=case_id, config=config, actions=actions, forbidden_actions=forbidden_actions
            )
        )
    return violations
