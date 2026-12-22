import os
import subprocess
import sys
import time
import uuid
from collections.abc import AsyncGenerator, Iterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from app.contracts.registry import get_llm
from app.contracts.testing import FakeLLM
from app.core.config import get_settings
from app.main import app

PLATFORM_ADMIN_TOKEN = get_settings().platform_admin_token

# Phase 2: the three mock tenant APIs (mock-tenants/), run as plain
# subprocesses on fixed test-only ports (distinct from the
# docker-compose.yml ports 9001-9003, which are for `make up`/`make seed`
# -- so pytest never fights a locally-running `docker compose up` for a
# port) for the duration of the test session. This needs no Docker: the
# same venv pytest runs in already has fastapi+uvicorn (api/pyproject.toml
# dependencies), and each mock app is a single-file FastAPI app with no
# dependency on the api/ package.
MOCK_TENANT_APIS = {
    "kapda-co": {"port": 19001, "token": "test-kapda-token"},
    "carefirst-clinic": {"port": 19002, "token": "test-carefirst-token"},
    "quicklend": {"port": 19003, "token": "test-quicklend-token"},
}
_MOCK_TENANTS_DIR = Path(__file__).resolve().parents[2] / "mock-tenants"


@pytest.fixture(scope="session")
def mock_tenant_apis() -> Iterator[dict[str, dict[str, int | str]]]:
    procs: list[subprocess.Popen[bytes]] = []
    for name, cfg in MOCK_TENANT_APIS.items():
        env = {**os.environ, "MOCK_API_TOKEN": str(cfg["token"])}
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--port", str(cfg["port"])],
            cwd=_MOCK_TENANTS_DIR / name,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        procs.append(proc)

    try:
        for name, cfg in MOCK_TENANT_APIS.items():
            for _ in range(100):
                try:
                    resp = httpx.get(f"http://localhost:{cfg['port']}/health", timeout=0.5)
                    if resp.status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError(f"mock tenant API {name!r} never became healthy")
        yield MOCK_TENANT_APIS
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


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


@pytest.fixture
def fake_llm() -> Iterator[FakeLLM]:
    """The shared `FakeLLM` instance `get_llm()` returns (cached, process
    -wide, since `LLM_PROVIDER=fake` in every test run -- see
    api/.env/.github/workflows/ci.yml). Scenario tests set `.rules`/
    `.default_rule` on it directly; reset to a blank slate before and
    after each test so rules never leak across tests."""
    llm = get_llm()
    assert isinstance(llm, FakeLLM), "LLM_PROVIDER must be 'fake' for tests -- see api/.env"
    llm.rules = []
    llm.calls = []
    yield llm
    llm.rules = []
    llm.calls = []
