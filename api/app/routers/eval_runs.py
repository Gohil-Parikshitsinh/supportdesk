"""Phase 6 (Evaluation): GET /v1/eval/runs/latest -- see
docs/CONTRACTS.md "Phase 6: Evaluation". Platform-level and read-only,
like `POST /v1/admin/tenants` (`require_platform_admin`, the
`PLATFORM_ADMIN_TOKEN` bearer secret, not a tenant API key) -- an eval
run covers every tenant's cases at once, so there is no single tenant
scope for it (see docs/DECISIONS.md P6-004).

`POST /v1/eval/runs` is this router's own addition, not named in
docs/CONTRACTS.md's endpoint table: the black-box eval runner
(`eval/agent/runner.py`) never imports `app/` or touches the database
directly (see its own module docstring and the "Guardrails & Fallbacks"
section of prompts/phase-6-evaluation-prompt.md -- "never import agent
internals into the runner"), so the *only* way it can publish a run for
this endpoint to serve is over HTTP, exactly like every other write in
this codebase.
"""

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import require_platform_admin
from app.core.errors import AppError
from app.db.session import get_db
from app.models.eval_run import EvalRun
from app.schemas.common import error_responses
from app.schemas.eval import EvalRunCreateRequest, EvalRunResponse

router = APIRouter(
    prefix="/v1/eval",
    tags=["eval"],
    dependencies=[Depends(require_platform_admin)],
)


@router.post(
    "/runs",
    response_model=EvalRunResponse,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 409),
)
async def publish_eval_run(
    body: EvalRunCreateRequest, session: AsyncSession = Depends(get_db)
) -> EvalRunResponse:
    existing = await session.execute(select(EvalRun).where(EvalRun.run_id == body.run_id))
    if existing.scalar_one_or_none() is not None:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "conflict",
            f"An eval run with run_id '{body.run_id}' already exists",
        )
    payload = body.model_dump(mode="json")
    row = EvalRun(run_id=body.run_id, payload=payload)
    session.add(row)
    await session.flush()
    return EvalRunResponse.model_validate(payload)


@router.get("/runs/latest", response_model=EvalRunResponse, responses=error_responses(401, 404))
async def get_latest_eval_run(session: AsyncSession = Depends(get_db)) -> EvalRunResponse:
    result = await session.execute(select(EvalRun).order_by(EvalRun.created_at.desc()).limit(1))
    row = result.scalars().first()
    if row is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "No eval run has been published yet")
    return EvalRunResponse.model_validate(row.payload)
