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


class EvalMetrics(BaseModel):
    groundedness: float = Field(ge=0, le=1)
    correct_escalation: float = Field(ge=0, le=1)
    policy_violations: int = Field(ge=0)


class EvalRunPayload(BaseModel):
    """The contract shape itself -- identical for the committed JSON file
    and the API response."""

    run_id: str
    created_at: datetime
    llm_model: str
    judge_model: str
    total: int
    metrics: EvalMetrics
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
