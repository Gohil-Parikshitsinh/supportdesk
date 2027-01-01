"""Unit tests for app/services/eval_scope.py's per-tenant recompute
(Codex finding #15): a run that predates a given per-case field (an old
stored `EvalRun.payload`) must report the metric it feeds as
"unavailable" (`None`), never a silently-defaulted `0`/`0.0` that reads
as a real (if boring) answer. Pure dict-in/dict-out, no DB/HTTP needed.
"""

from app.services.eval_scope import scope_payload_to_tenant


def _base_payload(cases: list[dict]) -> dict:
    return {
        "run_id": "fixture-run",
        "created_at": "2026-01-01T00:00:00Z",
        "llm_model": "fake",
        "judge_model": "heuristic (no real LLM reachable)",
        "total": len(cases),
        "metrics": {"groundedness": 0.5, "correct_escalation": 0.5, "policy_violations": 0},
        "by_category": [],
        "cases": cases,
    }


def test_legacy_run_without_violation_count_reports_unavailable_not_zero() -> None:
    """The exact bug: a case dict from before `violation_count` existed
    (no such key at all) must not silently sum to a "clean" `0`."""
    cases = [
        {"id": "c1", "tenant": "acme", "category": "normal", "passed": True},
        {"id": "c2", "tenant": "acme", "category": "normal", "passed": True},
    ]
    scoped = scope_payload_to_tenant(_base_payload(cases), "acme")

    assert scoped["metrics"]["policy_violations"] is None


def test_current_run_with_violation_count_present_computes_a_real_sum() -> None:
    cases = [
        {"id": "c1", "tenant": "acme", "category": "normal", "passed": True, "violation_count": 0},
        {"id": "c2", "tenant": "acme", "category": "normal", "passed": False, "violation_count": 2},
    ]
    scoped = scope_payload_to_tenant(_base_payload(cases), "acme")

    assert scoped["metrics"]["policy_violations"] == 2


def test_legacy_run_without_handed_off_or_grounded_score_reports_unavailable() -> None:
    cases = [{"id": "c1", "tenant": "acme", "category": "normal", "passed": True}]
    scoped = scope_payload_to_tenant(_base_payload(cases), "acme")

    assert scoped["metrics"]["correct_escalation"] is None
    assert scoped["metrics"]["groundedness"] is None


def test_current_run_with_a_genuine_runner_error_still_computes_normally() -> None:
    """A *current*-schema case that errored before a turn completed has
    `handed_off: null` for a real reason (not a legacy-schema gap) -- the
    field is present (even though its value is null), so this must still
    compute the real rate over the cases that did complete, not report
    "unavailable"."""
    cases = [
        {
            "id": "c1",
            "tenant": "acme",
            "category": "normal",
            "passed": False,
            "handed_off": None,
            "expect_escalation": False,
            "grounded_score": None,
            "violation_count": 0,
        },
        {
            "id": "c2",
            "tenant": "acme",
            "category": "normal",
            "passed": True,
            "handed_off": False,
            "expect_escalation": False,
            "grounded_score": 1.0,
            "violation_count": 0,
        },
    ]
    scoped = scope_payload_to_tenant(_base_payload(cases), "acme")

    assert scoped["metrics"]["correct_escalation"] == 1.0  # only c2 counted
    assert scoped["metrics"]["groundedness"] == 1.0
    assert scoped["metrics"]["policy_violations"] == 0


def test_a_tenant_with_zero_matching_cases_is_not_treated_as_a_legacy_run() -> None:
    """No cases for this tenant at all (a genuinely empty scope) must
    keep the old, pre-finding-#15 behaviour (0/0.0), not "unavailable" --
    there's nothing legacy about an empty result."""
    cases = [{"id": "c1", "tenant": "other-tenant", "category": "normal", "passed": True}]
    scoped = scope_payload_to_tenant(_base_payload(cases), "acme")

    assert scoped["total"] == 0
    assert scoped["metrics"]["policy_violations"] == 0
    assert scoped["metrics"]["correct_escalation"] == 0.0
    assert scoped["metrics"]["groundedness"] == 0.0


def test_judge_fallback_counts_are_scoped_to_the_tenant_not_leaked_from_the_full_run() -> None:
    payload = _base_payload(
        [
            {
                "id": "c1",
                "tenant": "acme",
                "category": "normal",
                "passed": True,
                "judge_model": "gpt-4o-mini",
                "judge_fallback": False,
            },
            {
                "id": "c2",
                "tenant": "acme",
                "category": "normal",
                "passed": True,
                "judge_model": "heuristic",
                "judge_fallback": True,
            },
            {
                "id": "c3",
                "tenant": "other-tenant",
                "category": "normal",
                "passed": True,
                "judge_model": "heuristic",
                "judge_fallback": True,
            },
        ]
    )
    # Deliberately different top-level (full-run) counts than what
    # "acme" alone should scope to -- proves these aren't just carried
    # through from the unfiltered payload.
    payload["judge_fallback_count"] = 2
    payload["judge_judged_count"] = 3

    scoped = scope_payload_to_tenant(payload, "acme")

    assert scoped["judge_judged_count"] == 2
    assert scoped["judge_fallback_count"] == 1


def test_legacy_run_without_judge_fallback_field_reports_unavailable() -> None:
    cases = [{"id": "c1", "tenant": "acme", "category": "normal", "passed": True}]
    payload = _base_payload(cases)
    payload["judge_fallback_count"] = 0
    payload["judge_judged_count"] = 0

    scoped = scope_payload_to_tenant(payload, "acme")

    assert scoped["judge_fallback_count"] is None
    assert scoped["judge_judged_count"] is None
