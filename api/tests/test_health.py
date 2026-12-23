import httpx
import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.routers import health as health_router


async def test_health_ok(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_ready_ok_when_db_and_redis_up(client: httpx.AsyncClient) -> None:
    resp = await client.get("/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["checks"]["database"]["ok"] is True
    assert body["checks"]["redis"]["ok"] is True


async def test_ready_fails_when_db_down(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken_engine = create_async_engine(
        "postgresql+asyncpg://nobody:nobody@localhost:1/nonexistent"
    )
    monkeypatch.setattr(health_router, "get_engine", lambda: broken_engine)

    resp = await client.get("/ready")

    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not_ready"
    assert body["checks"]["database"]["ok"] is False
    await broken_engine.dispose()
