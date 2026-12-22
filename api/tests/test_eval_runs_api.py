"""Contract tests for Phase 6's `GET /v1/eval/runs/latest` /
`POST /v1/eval/runs` -- see docs/CONTRACTS.md "Phase 6: Evaluation".
Platform-level (same `PLATFORM_ADMIN_TOKEN` bearer scheme as
`POST /v1/admin/tenants`), never a tenant-scoped API key.
"""

import httpx


def _sample_payload(run_id: str = "contract-test-run-1") -> dict:
    return {
        "run_id": run_id,
        "created_at": "2026-01-01T00:00:00Z",
        "llm_model": "fake",
        "judge_model": "heuristic (no real LLM reachable)",
        "total": 1,
        "metrics": {"groundedness": 1.0, "correct_escalation": 1.0, "policy_violations": 0},
        "by_category": [{"category": "normal", "count": 1, "passed": 1}],
        "cases": [
            {
                "id": "normal_kapda_001",
                "tenant": "kapda-co",
                "category": "normal",
                "passed": True,
                "failure_reason": None,
                "trace_url": None,
            }
        ],
    }


async def test_latest_is_404_before_any_run_is_published(
    client: httpx.AsyncClient, admin_headers: dict[str, str]
) -> None:
    resp = await client.get("/v1/eval/runs/latest", headers=admin_headers)
    assert resp.status_code == 404, resp.text
    assert resp.json()["error"]["code"] == "not_found"


async def test_latest_requires_platform_admin_token_not_a_tenant_key(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    resp = await client.get(
        "/v1/eval/runs/latest", headers={"Authorization": f"Bearer {tenant['admin_key']}"}
    )
    assert resp.status_code == 401, resp.text


async def test_publish_then_get_latest_round_trips_the_exact_contract_shape(
    client: httpx.AsyncClient, admin_headers: dict[str, str]
) -> None:
    payload = _sample_payload()
    create = await client.post("/v1/eval/runs", json=payload, headers=admin_headers)
    assert create.status_code == 201, create.text
    assert create.json() == payload

    get_latest = await client.get("/v1/eval/runs/latest", headers=admin_headers)
    assert get_latest.status_code == 200, get_latest.text
    assert get_latest.json() == payload


async def test_latest_returns_the_most_recently_published_run(
    client: httpx.AsyncClient, admin_headers: dict[str, str]
) -> None:
    first = _sample_payload("contract-test-run-a")
    second = _sample_payload("contract-test-run-b")
    second["created_at"] = "2026-01-02T00:00:00Z"

    await client.post("/v1/eval/runs", json=first, headers=admin_headers)
    await client.post("/v1/eval/runs", json=second, headers=admin_headers)

    resp = await client.get("/v1/eval/runs/latest", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["run_id"] == "contract-test-run-b"


async def test_publishing_the_same_run_id_twice_is_a_conflict(
    client: httpx.AsyncClient, admin_headers: dict[str, str]
) -> None:
    payload = _sample_payload("contract-test-dup")
    first = await client.post("/v1/eval/runs", json=payload, headers=admin_headers)
    assert first.status_code == 201, first.text

    second = await client.post("/v1/eval/runs", json=payload, headers=admin_headers)
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] == "conflict"
