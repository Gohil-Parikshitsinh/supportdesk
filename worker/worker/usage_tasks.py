"""`rollup_usage_daily`: a per-tenant, per-day usage aggregation cached in
Redis -- NOT the source of truth `GET /v1/usage` depends on
(`app/usage/service.py::get_usage_summary` always recomputes directly
from `usage_events`/`conversations`/`handoffs`; see docs/DECISIONS.md
P5-007 for why). This task exists for a future "last N days" dashboard
query that wants to avoid re-aggregating raw rows on every page load,
without ever being able to make the live endpoint disagree with the raw
events even if the cache is stale or was never populated.

Not wired into a Celery beat schedule -- this codebase has none yet (no
`celery_app.conf.beat_schedule` exists in any phase up to this one).
Enqueue it on demand (`rollup_usage_daily.delay(tenant_id=..., day=...)`)
or from a deploy-time cron once a later phase sets one up.
"""

import json
from datetime import date

from app.core.config import get_settings
from app.core.redis import get_redis
from app.usage.service import get_usage_summary
from sqlalchemy.ext.asyncio import AsyncSession

from worker.celery_app import celery_app
from worker.tenant_context import with_tenant_context


def cache_key_for(tenant_id: str, day: date) -> str:
    return f"usage_rollup:{tenant_id}:{day.isoformat()}"


async def _rollup_usage_daily_body(
    session: AsyncSession, *, tenant_id: str, day: str
) -> dict[str, object]:
    """The plain async body, exported separately from the Celery-task-
    wrapped `rollup_usage_daily` so a test can drive it directly against
    an already tenant-scoped session -- `with_tenant_context`'s
    `asyncio.run()` cannot nest inside a test's own already-running event
    loop (same reason `worker/worker/webhook_tasks.py::_deliver_once` is
    exported this way; see `api/tests/test_webhook_delivery.py`).

    `day` is an ISO date string (Celery/Redis task args must be JSON-
    serializable). Returns the one `DailyUsage` row computed for that
    single day, and caches it in Redis under `cache_key_for(...)`.
    """
    parsed_day = date.fromisoformat(day)
    summary = await get_usage_summary(session, from_date=parsed_day, to_date=parsed_day)
    payload = (
        summary.daily[0].model_dump(mode="json")
        if summary.daily
        else {
            "date": parsed_day.isoformat(),
            "conversations": 0,
            "resolved_by_bot": 0,
            "escalations": 0,
            "tool_calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
        }
    )

    redis = get_redis()
    await redis.set(
        cache_key_for(tenant_id, parsed_day),
        json.dumps(payload),
        ex=get_settings().usage_rollup_cache_ttl_seconds,
    )
    return payload


@celery_app.task(name="supportdesk.rollup_usage_daily")  # type: ignore[untyped-decorator]
@with_tenant_context
async def rollup_usage_daily(
    session: AsyncSession, *, tenant_id: str, day: str
) -> dict[str, object]:
    return await _rollup_usage_daily_body(session, tenant_id=tenant_id, day=day)
