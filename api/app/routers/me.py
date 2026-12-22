from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, get_current_auth
from app.db.session import get_db
from app.models.tenant import Tenant
from app.schemas.common import error_responses
from app.schemas.me import MeResponse

router = APIRouter(prefix="/v1", tags=["me"])


@router.get("/me", response_model=MeResponse, responses=error_responses(401))
async def me(
    auth: AuthContext = Depends(get_current_auth),
    session: AsyncSession = Depends(get_db),
) -> MeResponse:
    # tenants has no RLS (see docs/ARCHITECTURE.md), so this is a direct
    # lookup by the id auth already resolved -- not an isolation boundary.
    result = await session.execute(select(Tenant).where(Tenant.id == auth.tenant_id))
    tenant = result.scalar_one()
    return MeResponse(
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        tenant_slug=tenant.slug,
        key_id=auth.key_id,
        scopes=auth.scopes,
    )
