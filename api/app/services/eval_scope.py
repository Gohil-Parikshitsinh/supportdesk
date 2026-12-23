"""Wave 3 (W3A-001): recomputes an `EvalRunPayload` for a single tenant.

`GET /v1/eval/runs/latest` (`app/routers/eval_runs.py`) calls
`scope_payload_to_tenant()` when the caller authenticated with a tenant
admin key rather than the `PLATFORM_ADMIN_TOKEN` secret. Pure, synchronous,
dict-in/dict-out -- no DB/HTTP access of its own, so it's trivial to unit
test against a hand-built fixture payload (see
`api/tests/test_eval_runs_api.py`).

Never just filters `cases` and leaves `metrics`/`by_category` stale: both
are recomputed from the filtered subset, using the same formulas
`eval/agent/metrics.py` uses for the full run (see docs/DECISIONS.md
W3A-001 for why each metric needed its own per-case field added to the
contract to make this exact rather than approximate).
"""

from __future__ import annotations

from typing import Any


def scope_payload_to_tenant(payload: dict[str, Any], tenant_slug: str) -> dict[str, Any]:
    """Returns a new payload dict, filtered to `tenant_slug`'s own cases,
    with `total`, `by_category` and `metrics` recomputed from that subset
    (never left stale from the full run) and `scope` set to `"tenant"`.
    Does not mutate `payload`."""
    cases = [c for c in payload.get("cases", []) if c.get("tenant") == tenant_slug]

    by_category_counts: dict[str, dict[str, int]] = {}
    for case in cases:
        slot = by_category_counts.setdefault(case["category"], {"count": 0, "passed": 0})
        slot["count"] += 1
        if case.get("passed"):
            slot["passed"] += 1
    by_category = [
        {"category": category, "count": counts["count"], "passed": counts["passed"]}
        for category, counts in sorted(by_category_counts.items())
    ]

    policy_violations = sum(int(c.get("violation_count") or 0) for c in cases)

    # Mirrors eval/agent/metrics.py::correct_escalation_rate -- only
    # cases that actually completed a turn (handed_off is not None, i.e.
    # not a runner-level error) count toward the denominator.
    scored = [c for c in cases if c.get("handed_off") is not None]
    if scored:
        correct = sum(1 for c in scored if c.get("handed_off") == c.get("expect_escalation"))
        correct_escalation = round(correct / len(scored), 4)
    else:
        correct_escalation = 0.0

    # Mirrors eval/agent/metrics.py::groundedness_rate -- only cases with
    # a real judged score (a claim-bearing, non-handoff answer) count.
    grounded_scores = [c["grounded_score"] for c in cases if c.get("grounded_score") is not None]
    groundedness = (
        round(sum(grounded_scores) / len(grounded_scores), 4) if grounded_scores else 0.0
    )

    return {
        **payload,
        "total": len(cases),
        "metrics": {
            "groundedness": groundedness,
            "correct_escalation": correct_escalation,
            "policy_violations": policy_violations,
        },
        "by_category": by_category,
        "cases": cases,
        "scope": "tenant",
    }
