import uuid
from collections.abc import AsyncGenerator

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from app.core.config import get_settings
from app.main import app

PLATFORM_ADMIN_TOKEN = get_settings().platform_admin_token


@pytest_asyncio.fixture(autouse=True)
async def _clean_database() -> AsyncGenerator[None, None]:
    """Truncates every tenant table before each test.

    Uses the app engine with TRUNCATE run as superuser-free app role would
    fail (no TRUNCATE grant, by design -- the app role only gets
    SELECT/INSERT/UPDATE/DELETE), so this goes through the owner engine,
    exactly like Alembic does, never through request-serving code paths.
    """
    from app.db.session import get_owner_engine

    engine = get_owner_engine()
    async with engine.connect() as conn:
        await conn.execute(text("TRUNCATE tenants CASCADE"))
        await conn.commit()
    yield


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[httpx.AsyncClient, None]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
def admin_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {PLATFORM_ADMIN_TOKEN}"}


@pytest_asyncio.fixture
async def tenant_factory(client: httpx.AsyncClient, admin_headers: dict[str, str]):
    """Returns an async factory that creates a tenant via the real admin
    endpoint and returns (tenant_id, admin_key)."""

    async def _create(name: str | None = None) -> dict:
        slug = f"test-{uuid.uuid4().hex[:12]}"
        resp = await client.post(
            "/v1/admin/tenants",
            json={"name": name or slug, "slug": slug},
            headers=admin_headers,
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        return {
            "tenant_id": body["tenant"]["id"],
            "slug": slug,
            "admin_key": body["initial_api_key"]["key"],
            "admin_key_id": body["initial_api_key"]["id"],
        }

    return _create
