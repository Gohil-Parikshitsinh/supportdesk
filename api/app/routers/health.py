from fastapi import APIRouter, Response, status
from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import get_engine
from app.schemas.health import HealthResponse, ReadyCheck, ReadyResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/ready", response_model=ReadyResponse)
async def ready(response: Response) -> ReadyResponse:
    checks: dict[str, ReadyCheck] = {}

    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = ReadyCheck(ok=True)
    except Exception as exc:  # noqa: BLE001 - surface any DB failure as not-ready
        checks["database"] = ReadyCheck(ok=False, error=str(exc))

    redis_client: Redis = Redis.from_url(get_settings().redis_url)
    try:
        await redis_client.ping()
        checks["redis"] = ReadyCheck(ok=True)
    except Exception as exc:  # noqa: BLE001
        checks["redis"] = ReadyCheck(ok=False, error=str(exc))
    finally:
        await redis_client.aclose()

    all_ok = all(check.ok for check in checks.values())
    response.status_code = status.HTTP_200_OK if all_ok else status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadyResponse(status="ready" if all_ok else "not_ready", checks=checks)
