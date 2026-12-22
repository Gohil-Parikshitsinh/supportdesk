from functools import lru_cache

from redis.asyncio import Redis

from app.core.config import get_settings


@lru_cache
def get_redis() -> Redis:
    """Single shared async Redis client, used for the active-config cache
    (app/services/config/service.py). Phase 0 already depends on `redis`
    for Celery's broker/backend; this reuses the same server, a different
    logical use (an application-level cache, not a task queue).
    """
    client: Redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    return client
