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

from app.agent.checkpointer import ensure_checkpointer_schema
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


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _warm_checkpointer_schema_before_suite() -> None:
    """Runs `ensure_checkpointer_schema()` once, before any test in the
    suite gets a chance to open a request-level transaction --
    session-scoped autouse fixtures are set up before any function-scoped
    fixture or test body runs, for the very first test. This mirrors what
    `app/main.py`'s FastAPI lifespan hook already does for the real
    process (see docs/DECISIONS.md P4-009); the `client` fixture below
    builds the ASGI app via `httpx.ASGITransport` *without* running that
    lifespan, and some tests (e.g. test_chat_ws_contract.py's raw-
    websocket-handshake tests) build their own `ASGITransport` without
    even requesting `client` -- so this has to be a plain fixture that
    calls the function directly, not something wrapped around one
    particular fixture or app instance.

    Without this, the first test in the whole run to actually exercise
    the agent graph is the one that triggers `checkpointer_for_turn()`'s
    lazy fallback call to `ensure_checkpointer_schema()` for the very
    first time ever against this database -- at which point
    `AsyncPostgresSaver.setup()`'s `CREATE INDEX CONCURRENTLY` waits on
    that very test's own already-open request transaction, forever (see
    docs/DECISIONS.md P4-010). Reproduced 100% of the time against a
    genuinely fresh, migrated-but-never-turned database.
    """
    await ensure_checkpointer_schema()


@pytest.fixture(autouse=True)
def _rate_limiting_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Phase 7's rate limiter (app/middleware/rate_limit.py) buckets by
    request.client.host, which httpx's ASGITransport (every test's
    `client` fixture below) never sets -- every test in the whole suite
    would otherwise share one "unknown" IP bucket and start 429-ing each
    other well before any test reaches a per-test request budget. Off by
    default here (independent of whatever RATE_LIMIT_ENABLED happens to
    be in a given contributor's un-tracked api/.env); only
    test_middleware_rate_limit.py turns it back on, directly, to test it
    -- see docs/DECISIONS.md P7-005.
    """
    from app.middleware import rate_limit

    monkeypatch.setattr(rate_limit, "_ENABLED", False)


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
        # Phase 6: eval_runs is platform-level, not tenant-owned (no
        # tenant_id/FK to tenants -- see docs/DECISIONS.md P6-004), so
        # "TRUNCATE tenants CASCADE" above never reaches it; truncated
        # separately for the same per-test clean-slate guarantee.
        await conn.execute(text("TRUNCATE eval_runs"))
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
    llm.realistic = False
    yield llm
    llm.rules = []
    llm.calls = []
    llm.realistic = False
