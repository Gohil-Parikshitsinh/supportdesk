"""Phase 6 (Evaluation): the `eval_runs` contract shape -- see
docs/CONTRACTS.md "Phase 6: Evaluation". Matches
`eval/agent/results/latest.json` byte-for-byte; the eval runner
(`eval/agent/runner.py`, a plain HTTP client, never importing this
module or anything under `app/`) POSTs exactly this body to
`POST /v1/eval/runs` after writing the same JSON to disk.
"""

from datetime import datetime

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
