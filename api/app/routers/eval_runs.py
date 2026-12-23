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

Wave 3 (W3A-001): `GET /v1/eval/runs/latest` now also accepts a tenant
admin key (`sd_live_...`, `ADMIN_SCOPE`), not just `PLATFORM_ADMIN_TOKEN`
-- see docs/DECISIONS.md W3A-001. The platform secret still returns the
full, unfiltered run (`scope: "platform"`); a tenant admin key gets that
tenant's own cases only, with `by_category`/`metrics`/`total` recomputed
from the filtered subset (`app/services/eval_scope.py`), `scope:
"tenant"`. A widget key (`sd_pub_...`) is rejected with 403 -- this is
still an operator-facing endpoint, never exposed to the chat widget.
`POST /v1/eval/runs` is unaffected: publishing a run is still
platform-admin-only, since a run is always published for every tenant at
once.
"""

import secrets
from dataclasses import dataclass
from typing import Literal

from fastapi import APIRouter, Depends, Header, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, get_current_auth, require_platform_admin
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import ADMIN_SCOPE
from app.db.session import get_db
from app.models.eval_run import EvalRun
from app.models.tenant import Tenant
from app.schemas.common import error_responses
from app.schemas.eval import EvalRunCreateRequest, EvalRunResponse, EvalRunScopedResponse
from app.services.eval_scope import scope_payload_to_tenant

router = APIRouter(prefix="/v1/eval", tags=["eval"])


@dataclass(frozen=True)
class EvalAccess:
    scope: Literal["platform", "tenant"]
    tenant_slug: str | None = None


def _bearer_token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        return ""
    return authorization.split(" ", 1)[1].strip()


async def _require_eval_access(
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_db),
) -> EvalAccess:
    """Either the platform-admin secret (full, unfiltered run) or a
    tenant admin API key (that tenant's cases only). Tried in that order
    -- the platform secret is a single constant-time comparison, cheaper
    and independent of the database, and never collides with a real API
    key's format (see docs/DECISIONS.md W3A-001)."""
    token = _bearer_token(authorization)
    if token and secrets.compare_digest(token, get_settings().platform_admin_token):
        return EvalAccess(scope="platform")

    # Not the platform secret -- fall back to tenant-key resolution.
    # get_current_auth() raises AppError(401) itself for a missing/
    # malformed header or an unknown/revoked key, exactly like every
    # other tenant-scoped endpoint.
    auth: AuthContext = await get_current_auth(authorization=authorization, session=session)
    if ADMIN_SCOPE not in auth.scopes:
        raise AppError(
            403,
            "forbidden",
            f"API key is missing required scope: {ADMIN_SCOPE}",
            details={"required_scope": ADMIN_SCOPE, "scopes": auth.scopes},
        )
    tenant_row = await session.execute(select(Tenant.slug).where(Tenant.id == auth.tenant_id))
    tenant_slug = tenant_row.scalar_one()
    return EvalAccess(scope="tenant", tenant_slug=tenant_slug)


@router.post(
    "/runs",
    response_model=EvalRunResponse,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 409),
    dependencies=[Depends(require_platform_admin)],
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


@router.get(
    "/runs/latest",
    response_model=EvalRunScopedResponse,
    responses=error_responses(401, 403, 404),
)
async def get_latest_eval_run(
    access: EvalAccess = Depends(_require_eval_access),
    session: AsyncSession = Depends(get_db),
) -> EvalRunScopedResponse:
    result = await session.execute(select(EvalRun).order_by(EvalRun.created_at.desc()).limit(1))
    row = result.scalars().first()
    if row is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "No eval run has been published yet")

    if access.scope == "platform":
        return EvalRunScopedResponse.model_validate({**row.payload, "scope": "platform"})

    assert access.tenant_slug is not None
    scoped = scope_payload_to_tenant(row.payload, access.tenant_slug)
    return EvalRunScopedResponse.model_validate(scoped)
