"""Unit tests for eval/agent/runner.py's chunk-content fetch (Codex
finding #12): the groundedness judge must be given the real cited chunk
text, not just the citation label, fetched through the admin
`GET /v1/documents/chunks/{chunk_id}` endpoint (api/app/routers/
documents.py) -- see docs/DECISIONS.md W4B-003.

Mocks the HTTP layer with `respx` (already a dependency of `api/`'s own
test suite) -- never a real network call, never a real LLM. Plain
`asyncio.run()` rather than an `async def` test function + pytest-asyncio
marker: this directory's tests run via `pytest ../eval/agent/tests` from
`api/` (see the Makefile's `eval-unit-tests` target), which picks up the
*workspace root* `pyproject.toml` (no `[tool.pytest.ini_options]` of its
own) rather than `api/pyproject.toml`'s `asyncio_mode = "auto"` -- so an
`async def` test here would need its own marker setup. Driving the event
loop directly sidesteps that entirely.
"""

import asyncio
import time

import httpx
import respx
from runner import _chunk_content_cache, _get_chunk_content, _sources_for_grounding

BASE_URL = "http://eval-test"


async def _run_sources(citations: list[dict]) -> list[str]:
    async with httpx.AsyncClient() as client:
        return await _sources_for_grounding(client, BASE_URL, "admin-key-123", citations)


@respx.mock
def test_sources_for_grounding_fetches_the_real_chunk_content() -> None:
    _chunk_content_cache.clear()
    chunk_id = "11111111-1111-1111-1111-111111111111"
    respx.get(f"{BASE_URL}/v1/documents/chunks/{chunk_id}").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": chunk_id,
                "document_id": "22222222-2222-2222-2222-222222222222",
                "content": "Refunds must be requested within 7 days of delivery.",
                "section": "2.1",
                "page": 1,
            },
        )
    )
    citations = [{"chunk_id": chunk_id, "document_id": "doc-1", "label": "Refund Policy §2.1"}]

    sources = asyncio.run(_run_sources(citations))

    assert sources == ["Refunds must be requested within 7 days of delivery."]


@respx.mock
def test_sources_for_grounding_falls_back_to_the_label_on_fetch_failure() -> None:
    """A chunk that can't be fetched (404, or any other failure) must
    never blank out the judge's input -- it falls back to the citation
    label, the old (pre-fix) behaviour, rather than failing the case."""
    _chunk_content_cache.clear()
    chunk_id = "33333333-3333-3333-3333-333333333333"
    respx.get(f"{BASE_URL}/v1/documents/chunks/{chunk_id}").mock(return_value=httpx.Response(404))
    citations = [{"chunk_id": chunk_id, "document_id": "doc-1", "label": "Refund Policy §2.1"}]

    sources = asyncio.run(_run_sources(citations))

    assert sources == ["Refund Policy §2.1"]


@respx.mock
def test_chunk_content_is_fetched_once_and_cached() -> None:
    _chunk_content_cache.clear()
    chunk_id = "44444444-4444-4444-4444-444444444444"
    route = respx.get(f"{BASE_URL}/v1/documents/chunks/{chunk_id}").mock(
        return_value=httpx.Response(200, json={"content": "Standard shipping takes 5-7 days."})
    )

    async def _fetch_twice() -> tuple[str | None, str | None]:
        async with httpx.AsyncClient() as client:
            first = await _get_chunk_content(client, BASE_URL, "admin-key-123", chunk_id)
            second = await _get_chunk_content(client, BASE_URL, "admin-key-123", chunk_id)
            return first, second

    first, second = asyncio.run(_fetch_twice())

    assert first == second == "Standard shipping takes 5-7 days."
    assert route.call_count == 1


@respx.mock
def test_chunk_fetch_does_not_retry_and_stays_well_under_the_case_timeout() -> None:
    """Codex review round 2 (W4B-011): this must be a single attempt with
    a short timeout, not `_request_with_retries` (3 attempts x up to the
    client's 30s timeout, plus backoff sleeps -- tens of seconds, able to
    blow through `--case-timeout`'s whole 60s default budget on its own).
    A connection failure must come back fast (well under even the short
    per-fetch timeout) and the route must only ever be hit once."""
    _chunk_content_cache.clear()
    chunk_id = "55555555-5555-5555-5555-555555555555"
    route = respx.get(f"{BASE_URL}/v1/documents/chunks/{chunk_id}").mock(
        side_effect=httpx.ConnectError("connection refused")
    )
    citations = [{"chunk_id": chunk_id, "document_id": "doc-1", "label": "Refund Policy §2.1"}]

    started = time.monotonic()
    sources = asyncio.run(_run_sources(citations))
    elapsed = time.monotonic() - started

    assert sources == ["Refund Policy §2.1"]
    assert route.call_count == 1
    assert elapsed < 2.0


@respx.mock
def test_sources_for_grounding_fetches_multiple_citations_concurrently() -> None:
    """Codex review round 4 (W4B-015): a tenant's `retrieval.
    rerank_top_n` can be as high as 50 (app/schemas/retrieval.py) --
    fetching each citation's chunk one at a time, each up to
    `CHUNK_FETCH_TIMEOUT_SECONDS`, could on its own exceed
    `--case-timeout`'s whole default budget. Concurrent fetches must
    bound the *aggregate* wait to roughly one fetch's latency, not
    `len(citations)` of them."""
    _chunk_content_cache.clear()
    per_fetch_delay = 0.3
    chunk_ids = [f"chunk-concurrent-{i}" for i in range(5)]

    async def _delayed_response(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(per_fetch_delay)
        return httpx.Response(200, json={"content": f"content for {request.url}"})

    for chunk_id in chunk_ids:
        respx.get(f"{BASE_URL}/v1/documents/chunks/{chunk_id}").mock(
            side_effect=_delayed_response
        )
    citations = [
        {"chunk_id": chunk_id, "document_id": "doc-1", "label": f"label-{chunk_id}"}
        for chunk_id in chunk_ids
    ]

    started = time.monotonic()
    sources = asyncio.run(_run_sources(citations))
    elapsed = time.monotonic() - started

    assert len(sources) == 5
    # A serial loop would take at least 5 * per_fetch_delay (~1.5s); a
    # concurrent one stays close to a single delay.
    assert elapsed < per_fetch_delay * 2
