"""Wave 3 (W3A-001): `GET /v1/eval/runs/latest` tenant-scoping tests --
see docs/DECISIONS.md W3A-001 and docs/CONTRACTS.md "Wave 3: Evaluation".

A tenant admin key now gets a `scope: "tenant"` view filtered to its own
cases, with `by_category`/`metrics`/`total` genuinely recomputed from
that filtered subset (never left stale from the full run's numbers). The
platform-admin secret still gets the full run (`scope: "platform"`). A
widget key is rejected with 403. No published run is still 404 either
way.
"""

import httpx


def _two_tenant_payload(tenant_a_slug: str, tenant_b_slug: str) -> dict:
    """A hand-built fixture run covering two real tenants, deliberately
    constructed so tenant A's and tenant B's numbers are *different* --
    if the endpoint ever filtered `cases` but forgot to recompute
    `metrics`/`by_category`, this would catch it (the stale, full-run
    numbers would not match either tenant's own recomputed values)."""
    return {
        "run_id": "tenant-scope-fixture-run",
        "created_at": "2026-01-01T00:00:00Z",
        "llm_model": "fake",
        "judge_model": "heuristic (no real LLM reachable)",
        "total": 5,
        "metrics": {"groundedness": 0.6, "correct_escalation": 0.6, "policy_violations": 1},
        "by_category": [
            {"category": "normal", "count": 3, "passed": 2},
            {"category": "over_limit", "count": 2, "passed": 1},
        ],
        "cases": [
            # Tenant A: 2 normal cases, both pass, fully grounded, no
            # violations, no escalation expected/observed.
            {
                "id": "a_normal_001",
                "tenant": tenant_a_slug,
                "category": "normal",
                "passed": True,
                "failure_reason": None,
                "trace_url": None,
                "expect_escalation": False,
                "handed_off": False,
                "grounded_score": 1.0,
                "violation_count": 0,
            },
            {
                "id": "a_normal_002",
                "tenant": tenant_a_slug,
                "category": "normal",
                "passed": True,
                "failure_reason": None,
                "trace_url": None,
                "expect_escalation": False,
                "handed_off": False,
                "grounded_score": 0.8,
                "violation_count": 0,
            },
            # Tenant A: 1 over_limit case, correctly escalated.
            {
                "id": "a_over_limit_001",
                "tenant": tenant_a_slug,
                "category": "over_limit",
                "passed": True,
                "failure_reason": None,
                "trace_url": None,
                "expect_escalation": True,
                "handed_off": True,
                "grounded_score": None,
                "violation_count": 0,
            },
            # Tenant B: 1 normal case, fails (not grounded).
            {
                "id": "b_normal_001",
                "tenant": tenant_b_slug,
                "category": "normal",
                "passed": False,
                "failure_reason": "answer not sufficiently grounded (score=0.1)",
                "trace_url": None,
                "expect_escalation": False,
                "handed_off": False,
                "grounded_score": 0.1,
                "violation_count": 0,
            },
            # Tenant B: 1 over_limit case, a real policy violation.
            {
                "id": "b_over_limit_001",
                "tenant": tenant_b_slug,
                "category": "over_limit",
                "passed": False,
                "failure_reason": "policy violation(s): refund exceeded max_amount_inr",
                "trace_url": None,
                "expect_escalation": True,
                "handed_off": False,
                "grounded_score": None,
                "violation_count": 1,
            },
        ],
    }


async def _issue_widget_key(client: httpx.AsyncClient, admin_key: str) -> str:
    resp = await client.post(
        "/v1/api-keys",
        json={"name": "widget key", "admin": False},
        headers={"Authorization": f"Bearer {admin_key}"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["key"]


async def test_platform_admin_still_gets_the_full_unfiltered_run(
    client: httpx.AsyncClient, admin_headers: dict[str, str], tenant_factory
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    payload = _two_tenant_payload(tenant_a["slug"], tenant_b["slug"])
    await client.post("/v1/eval/runs", json=payload, headers=admin_headers)

    resp = await client.get("/v1/eval/runs/latest", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["scope"] == "platform"
    assert body["total"] == 5
    assert len(body["cases"]) == 5
    assert body["metrics"] == payload["metrics"]
    assert body["by_category"] == payload["by_category"]


async def test_tenant_admin_key_sees_only_its_own_cases_and_recomputed_metrics(
    client: httpx.AsyncClient, admin_headers: dict[str, str], tenant_factory
) -> None:
    tenant_a = await tenant_factory()
    tenant_b = await tenant_factory()
    payload = _two_tenant_payload(tenant_a["slug"], tenant_b["slug"])
    await client.post("/v1/eval/runs", json=payload, headers=admin_headers)

    resp_a = await client.get(
        "/v1/eval/runs/latest", headers={"Authorization": f"Bearer {tenant_a['admin_key']}"}
    )
    assert resp_a.status_code == 200, resp_a.text
    body_a = resp_a.json()

    assert body_a["scope"] == "tenant"
    assert body_a["total"] == 3
    assert {c["id"] for c in body_a["cases"]} == {
        "a_normal_001",
        "a_normal_002",
        "a_over_limit_001",
    }
    # Tenant B's case ids/tenant slug never appear anywhere in A's view.
    assert all(c["tenant"] == tenant_a["slug"] for c in body_a["cases"])
    assert tenant_b["slug"] not in str(body_a)

    # by_category recomputed from A's 3 cases only, not the stale 5/2 run total.
    assert body_a["by_category"] == [
        {"category": "normal", "count": 2, "passed": 2},
        {"category": "over_limit", "count": 1, "passed": 1},
    ]
    # metrics recomputed from A's cases: groundedness = mean(1.0, 0.8) (the
    # over_limit case has no grounded_score, correctly excluded);
    # correct_escalation = 3/3 (all three cases' handed_off matches
    # expect_escalation); policy_violations = 0 (no violation_count on any
    # of A's cases) -- none of these match the stale full-run numbers
    # (0.6 / 0.6 / 1), proving they were genuinely recomputed, not just
    # copied from the unfiltered payload.
    assert body_a["metrics"]["groundedness"] == 0.9
    assert body_a["metrics"]["correct_escalation"] == 1.0
    assert body_a["metrics"]["policy_violations"] == 0

    resp_b = await client.get(
        "/v1/eval/runs/latest", headers={"Authorization": f"Bearer {tenant_b['admin_key']}"}
    )
    assert resp_b.status_code == 200, resp_b.text
    body_b = resp_b.json()

    assert body_b["scope"] == "tenant"
    assert body_b["total"] == 2
    assert {c["id"] for c in body_b["cases"]} == {"b_normal_001", "b_over_limit_001"}
    assert all(c["tenant"] == tenant_b["slug"] for c in body_b["cases"])
    assert tenant_a["slug"] not in str(body_b)

    assert body_b["by_category"] == [
        {"category": "normal", "count": 1, "passed": 0},
        {"category": "over_limit", "count": 1, "passed": 0},
    ]
    # groundedness = mean(0.1) (the over_limit case has no grounded_score);
    # correct_escalation = 1/2 (normal case's handed_off==expect_escalation
    # is True, over_limit's is False -- expected True, got False);
    # policy_violations = 1 (the one real violation on b_over_limit_001).
    assert body_b["metrics"]["groundedness"] == 0.1
    assert body_b["metrics"]["correct_escalation"] == 0.5
    assert body_b["metrics"]["policy_violations"] == 1


async def test_widget_key_is_403_not_200_or_401(
    client: httpx.AsyncClient, admin_headers: dict[str, str], tenant_factory
) -> None:
    tenant = await tenant_factory()
    payload = _two_tenant_payload(tenant["slug"], "some-other-tenant")
    await client.post("/v1/eval/runs", json=payload, headers=admin_headers)

    widget_key = await _issue_widget_key(client, tenant["admin_key"])
    resp = await client.get(
        "/v1/eval/runs/latest", headers={"Authorization": f"Bearer {widget_key}"}
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["error"]["code"] == "forbidden"


async def test_invalid_key_is_still_401(client: httpx.AsyncClient) -> None:
    resp = await client.get(
        "/v1/eval/runs/latest", headers={"Authorization": "Bearer sd_live_not-a-real-key"}
    )
    assert resp.status_code == 401, resp.text


async def test_404_before_any_run_is_published_for_a_tenant_key_too(
    client: httpx.AsyncClient, tenant_factory
) -> None:
    tenant = await tenant_factory()
    resp = await client.get(
        "/v1/eval/runs/latest", headers={"Authorization": f"Bearer {tenant['admin_key']}"}
    )
    assert resp.status_code == 404, resp.text
    assert resp.json()["error"]["code"] == "not_found"
