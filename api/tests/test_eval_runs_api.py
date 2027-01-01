"""Contract tests for Phase 6/Wave 3's `GET /v1/eval/runs/latest` /
`POST /v1/eval/runs` -- see docs/CONTRACTS.md "Phase 6: Evaluation" and
"Wave 3: Evaluation". `POST /v1/eval/runs` stays platform-level only
(same `PLATFORM_ADMIN_TOKEN` bearer scheme as `POST /v1/admin/tenants`).
`GET /v1/eval/runs/latest` now also accepts a tenant admin key, scoped to
that tenant's own cases (see docs/DECISIONS.md W3A-001) -- see
test_eval_runs_api_tenant_scope.py for that behaviour in depth; this file
keeps the original platform-admin-only contract tests.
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
        # W4B-004 (Codex finding #13): run-wide judge-fallback disclosure.
        "judge_fallback_count": 0,
        "judge_judged_count": 1,
        "by_category": [{"category": "normal", "count": 1, "passed": 1}],
        "cases": [
            {
                "id": "normal_kapda_001",
                "tenant": "kapda-co",
                "category": "normal",
                "passed": True,
                "failure_reason": None,
                "trace_url": None,
                "expect_escalation": False,
                "handed_off": False,
                "grounded_score": 1.0,
                "violation_count": 0,
                "judge_model": "heuristic",
                "judge_fallback": True,
            }
        ],
    }


async def test_latest_is_404_before_any_run_is_published(
    client: httpx.AsyncClient, admin_headers: dict[str, str]
) -> None:
    resp = await client.get("/v1/eval/runs/latest", headers=admin_headers)
    assert resp.status_code == 404, resp.text
    assert resp.json()["error"]["code"] == "not_found"


async def test_latest_with_a_tenant_admin_key_is_200_scoped_not_401(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    """Wave 3 (W3A-001): a tenant admin key used to be rejected outright
    (401) -- it's now a legitimate, tenant-scoped caller. See
    test_eval_runs_api_tenant_scope.py for the full scoping behaviour;
    this just confirms the old blanket-401 contract is gone."""
    tenant = await tenant_factory()
    resp = await client.get(
        "/v1/eval/runs/latest", headers={"Authorization": f"Bearer {tenant['admin_key']}"}
    )
    # No run published yet -- still 404, same as the platform-admin path,
    # never a 401/403 for a key that is otherwise valid and in-scope.
    assert resp.status_code == 404, resp.text


async def test_publish_then_get_latest_round_trips_the_exact_contract_shape(
    client: httpx.AsyncClient, admin_headers: dict[str, str]
) -> None:
    payload = _sample_payload()
    create = await client.post("/v1/eval/runs", json=payload, headers=admin_headers)
    assert create.status_code == 201, create.text
    assert create.json() == payload

    get_latest = await client.get("/v1/eval/runs/latest", headers=admin_headers)
    assert get_latest.status_code == 200, get_latest.text
    assert get_latest.json() == {**payload, "scope": "platform"}


async def test_publishing_a_legacy_payload_without_the_new_judge_fallback_fields_still_works(
    client: httpx.AsyncClient, admin_headers: dict[str, str]
) -> None:
    """W4B-004/W4B-005 (Codex findings #13/#15): `judge_fallback_count`/
    `judge_judged_count` (and each case's `judge_model`/`judge_fallback`)
    are purely additive -- an older-shaped client/stored payload that
    never set them must still publish and round-trip cleanly, with the
    new fields simply defaulting to `None` (see app/schemas/eval.py and
    app/services/eval_scope.py's own "unavailable" handling for a
    tenant-scoped read of a run like this one)."""
    payload = _sample_payload("legacy-shape-run")
    del payload["judge_fallback_count"]
    del payload["judge_judged_count"]
    del payload["cases"][0]["judge_model"]
    del payload["cases"][0]["judge_fallback"]

    create = await client.post("/v1/eval/runs", json=payload, headers=admin_headers)
    assert create.status_code == 201, create.text
    body = create.json()
    assert body["judge_fallback_count"] is None
    assert body["judge_judged_count"] is None
    assert body["cases"][0]["judge_model"] is None
    assert body["cases"][0]["judge_fallback"] is None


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
