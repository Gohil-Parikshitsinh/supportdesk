"""Phase 6 (Evaluation): the `eval_runs` contract shape -- see
docs/CONTRACTS.md "Phase 6: Evaluation". Matches
`eval/agent/results/latest.json` byte-for-byte; the eval runner
(`eval/agent/runner.py`, a plain HTTP client, never importing this
module or anything under `app/`) POSTs exactly this body to
`POST /v1/eval/runs` after writing the same JSON to disk.

Wave 3 (W3A-001): `GET /v1/eval/runs/latest` is now also usable by a
tenant admin key (not just `PLATFORM_ADMIN_TOKEN`), filtered to that
tenant's own cases -- see docs/DECISIONS.md W3A-001 and
docs/CONTRACTS.md "Wave 3: Evaluation". Four fields were added to
`EvalCaseResult` (`expect_escalation`, `handed_off`, `grounded_score`,
`violation_count`), all optional with defaults, purely additive: an
older stored payload that never set them still validates, it just can't
be faithfully re-scored for a tenant-filtered view (see
`app/services/eval_scope.py`). `eval/agent/metrics.py::case_results()`
was updated to populate them for every new run (see docs/DECISIONS.md
W3A-001) so the recompute is exact for any run published from here on.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class EvalCategoryResult(BaseModel):
    category: str
    count: int
    passed: int


class EvalCaseResult(BaseModel):
    id: str
    tenant: str
    category: str
    passed: bool
    failure_reason: str | None = None
    trace_url: str | None = None
    # Wave 3 (W3A-001) additions -- see this module's docstring. Optional
    # so an older stored payload (no such fields) still validates.
    expect_escalation: bool | None = None
    handed_off: bool | None = None
    grounded_score: float | None = None
    violation_count: int = 0
    # W4B-004/W4B-005 (Codex findings #13/#15): which judge actually
    # scored this case's `grounded_score` ("heuristic" or a real model
    # name), and whether that was a fallback -- both `None` when this
    # case was never judged at all (no `grounded_score`), exactly like
    # `grounded_score` itself. Without these two declared here, Pydantic
    # would silently drop them from the stored payload at
    # `POST /v1/eval/runs` (unrecognized fields are ignored, not an
    # error) -- see `eval/agent/metrics.py::case_results()`, which is
    # where they're actually populated for a new run.
    judge_model: str | None = None
    judge_fallback: bool | None = None


class EvalMetrics(BaseModel):
    # W4B-005 (Codex finding #15): all three now nullable -- `None` means
    # "unavailable", for a run (or a tenant-scoped recompute of one, see
    # app/services/eval_scope.py) that predates the per-case fields each
    # metric is computed from, never a real `0`/`0.0` that would look
    # like an honest (if bad) score. A current run's runner.py always
    # supplies a real number (0.0 is a genuine "no cases" answer there,
    # not "unavailable") -- only a legacy stored run's tenant-scoped view
    # can actually produce `None` today.
    groundedness: float | None = Field(default=None, ge=0, le=1)
    correct_escalation: float | None = Field(default=None, ge=0, le=1)
    policy_violations: int | None = Field(default=None, ge=0)


class EvalRunPayload(BaseModel):
    """The contract shape itself -- identical for the committed JSON file
    and the API response."""

    run_id: str
    created_at: datetime
    llm_model: str
    judge_model: str
    total: int
    metrics: EvalMetrics
    # W4B-004 (Codex finding #13): run-wide fallback disclosure, purely
    # additive (both `None` for any run/scope that predates them -- see
    # EvalMetrics' own note on nullability above).
    judge_fallback_count: int | None = None
    judge_judged_count: int | None = None
    by_category: list[EvalCategoryResult] = Field(default_factory=list)
    cases: list[EvalCaseResult] = Field(default_factory=list)


class EvalRunCreateRequest(EvalRunPayload):
    """Same shape as the payload -- a distinct request model so the
    OpenAPI document names the two independently even though they never
    diverge in practice."""


# GET /v1/eval/runs/latest returns exactly the contract shape
# (EvalRunPayload) -- "that JSON", per docs/CONTRACTS.md -- not wrapped
# in any envelope.
EvalRunResponse = EvalRunPayload


class EvalRunScopedResponse(EvalRunPayload):
    """Wave 3 (W3A-001): `GET /v1/eval/runs/latest`'s actual response
    model -- `EvalRunPayload` plus one new field. `scope == "platform"`
    for the `PLATFORM_ADMIN_TOKEN` caller (the full, unfiltered run,
    exactly as before); `scope == "tenant"` for a tenant admin key
    (`cases`/`by_category`/`metrics`/`total` all recomputed from that
    tenant's own cases only -- see `app/services/eval_scope.py`). Not
    used by `POST /v1/eval/runs`, which never has a tenant scope to
    report (a run always covers every tenant at once when published)."""

    scope: Literal["platform", "tenant"]
