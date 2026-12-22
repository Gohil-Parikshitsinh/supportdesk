"""`GET /v1/usage?from=&to=` -- see docs/CONTRACTS.md "Phase 5: usage"."""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, require_scope
from app.core.errors import AppError
from app.core.security import ADMIN_SCOPE
from app.db.session import get_db
from app.schemas.common import error_responses
from app.usage.service import UsageSummary, get_usage_summary

router = APIRouter(prefix="/v1/usage", tags=["usage"])

MAX_RANGE_DAYS = 366


@router.get("", response_model=UsageSummary, responses=error_responses(400, 401, 403))
async def get_usage(
    from_: date = Query(alias="from"),
    to: date = Query(),
    auth: AuthContext = Depends(require_scope(ADMIN_SCOPE)),
    session: AsyncSession = Depends(get_db),
) -> UsageSummary:
    if to < from_:
        raise AppError(400, "validation_error", "`to` must not be before `from`")
    if (to - from_) > timedelta(days=MAX_RANGE_DAYS):
        raise AppError(400, "validation_error", f"Range must not exceed {MAX_RANGE_DAYS} days")
    return await get_usage_summary(session, from_date=from_, to_date=to)
