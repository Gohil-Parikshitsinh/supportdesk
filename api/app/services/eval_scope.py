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

W4B-005 (Codex finding #15): `payload["cases"]` is the *raw stored*
dict for this run -- it comes straight from `EvalRun.payload` (jsonb),
not re-validated against today's `app.schemas.eval` models first, so a
run published before a given per-case field existed (`violation_count`,
`grounded_score`'s denominator fields, `judge_model`/`judge_fallback`,
...) simply has no such key on any of its cases at all. The recompute
below must tell that apart from a *current* run's case that legitimately
has the field set to `0`/`False`/`None` -- conflating the two would
silently report "0 violations"/"100% real-judge" for a run that simply
never recorded the data, which reads as a real (if boring) answer
instead of "we don't know". See `_field_ever_present()`.
"""

from __future__ import annotations

from typing import Any


def _field_ever_present(cases: list[dict[str, Any]], key: str) -> bool:
    """True iff at least one of `cases` carries `key` in its own dict at
    all (whatever its value) -- false only when *every* case predates
    that field being added to the contract, i.e. a genuinely old stored
    run. An empty `cases` list (a tenant with no matching cases in this
    run, not an old-schema problem) is handled by the caller, not here."""
    return any(key in c for c in cases)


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

    # `cases and not _field_ever_present(...)` is `False` (falls through
    # to the normal computation below) both when `cases` is non-empty and
    # the field is present, *and* when `cases` is empty in the first
    # place (nothing to be "unavailable" about -- that's just a tenant
    # with zero matching cases in this run, the pre-existing behaviour).
    policy_violations: int | None
    if cases and not _field_ever_present(cases, "violation_count"):
        policy_violations = None
    else:
        policy_violations = sum(int(c.get("violation_count") or 0) for c in cases)

    # Mirrors eval/agent/metrics.py::correct_escalation_rate -- only
    # cases that actually completed a turn (handed_off is not None, i.e.
    # not a runner-level error) count toward the denominator.
    correct_escalation: float | None
    if cases and not _field_ever_present(cases, "handed_off"):
        correct_escalation = None
    else:
        scored = [c for c in cases if c.get("handed_off") is not None]
        if scored:
            correct = sum(1 for c in scored if c.get("handed_off") == c.get("expect_escalation"))
            correct_escalation = round(correct / len(scored), 4)
        else:
            correct_escalation = 0.0

    # Mirrors eval/agent/metrics.py::groundedness_rate -- only cases with
    # a real judged score (a claim-bearing, non-handoff answer) count.
    groundedness: float | None
    if cases and not _field_ever_present(cases, "grounded_score"):
        groundedness = None
    else:
        grounded_scores = [
            c["grounded_score"] for c in cases if c.get("grounded_score") is not None
        ]
        groundedness = (
            round(sum(grounded_scores) / len(grounded_scores), 4) if grounded_scores else 0.0
        )

    # W4B-004/W4B-005 (Codex findings #13/#15): same tenant-scoped
    # recompute discipline for the judge-fallback disclosure -- `**payload`
    # alone would otherwise leak the *full run's* unscoped counts into a
    # tenant view (stale, and not even this tenant's own data), and an old
    # run predating `judge_model`/`judge_fallback` must say "unavailable"
    # here too, not "0 fallbacks" (which reads as "the real judge scored
    # every one of this tenant's cases").
    judge_fallback_count: int | None
    judge_judged_count: int | None
    if cases and not _field_ever_present(cases, "judge_fallback"):
        judge_fallback_count = None
        judge_judged_count = None
    else:
        judged = [c for c in cases if c.get("judge_fallback") is not None]
        judge_fallback_count = sum(1 for c in judged if c.get("judge_fallback"))
        judge_judged_count = len(judged)

    return {
        **payload,
        "total": len(cases),
        "metrics": {
            "groundedness": groundedness,
            "correct_escalation": correct_escalation,
            "policy_violations": policy_violations,
        },
        "judge_fallback_count": judge_fallback_count,
        "judge_judged_count": judge_judged_count,
        "by_category": by_category,
        "cases": cases,
        "scope": "tenant",
    }
