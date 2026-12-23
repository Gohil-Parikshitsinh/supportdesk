"""W4A-001 security tests: `customer_ref` on a chat request is caller-
supplied and must never be trusted for an ownership-scoped tool call on
its own. See docs/CONTRACTS.md "Customer identity" and
`app/agent/identity.py`/`app/agent/policy.py`.

Attack demonstrated: with only a widget key (never an admin key), start
a brand-new conversation that *claims* another customer's (here: the
real owner's own) `customer_ref` and ask the agent to look up a
loan scoped to that customer_ref. Pre-fix, the policy validator compared
the resource's fixture-owner against the raw, caller-supplied
`customer_ref` and happily executed the tool call purely because the
strings matched -- there was never any proof the caller actually *was*
that customer. Post-fix, a widget conversation with no verified identity
(no valid `customer_token`) must escalate instead, regardless of whether
the claimed `customer_ref` happens to match the resource's real owner;
only a verified identity (a valid `customer_token`, minted by the
tenant's own backend through the admin-scoped `POST /v1/chat/customer-
tokens`) can actually execute an ownership-scoped tool call.
"""

import re
import uuid
from pathlib import Path

import httpx

from app.contracts.models import ToolCall
from app.contracts.testing import FakeLLM, FakeLLMRule

SEED_CONFIGS_DIR = Path(__file__).resolve().parents[2] / "seed" / "configs"

QUICKLEND_SLUG = "quicklend"
OWNER_OF_QL_5001 = "+91-98765-00001"
OWNER_OF_QL_5002 = "+91-98765-00002"


def _admin_headers(tenant: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {tenant['admin_key']}"}


async def _issue_widget_key(client: httpx.AsyncClient, tenant: dict) -> str:
    resp = await client.post(
        "/v1/api-keys", json={"name": "widget", "admin": False}, headers=_admin_headers(tenant)
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["key"])


async def _setup_quicklend_tenant(
    client: httpx.AsyncClient, admin_headers: dict[str, str], mock_tenant_apis
) -> dict:
    resp = await client.post(
        "/v1/admin/tenants",
        json={"name": QUICKLEND_SLUG, "slug": QUICKLEND_SLUG},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    tenant = {
        "tenant_id": body["tenant"]["id"],
        "admin_key": body["initial_api_key"]["key"],
    }
    headers = _admin_headers(tenant)
    port = mock_tenant_apis[QUICKLEND_SLUG]["port"]
    token = str(mock_tenant_apis[QUICKLEND_SLUG]["token"])

    await client.post(
        "/v1/tools/import",
        json={"url": f"http://localhost:{port}/openapi.json", "base_url": f"http://localhost:{port}"},
        headers=headers,
    )
    tools = (await client.get("/v1/tools", headers=headers)).json()
    tool = next(t for t in tools if t["name"] == "get_loan")
    await client.patch(f"/v1/tools/{tool['id']}", json={"enabled": True}, headers=headers)
    await client.put(f"/v1/tools/{tool['id']}/secret", json={"value": token}, headers=headers)

    yaml_text = (SEED_CONFIGS_DIR / f"{QUICKLEND_SLUG}.yaml").read_text()
    config_resp = await client.post("/v1/config", json={"yaml_text": yaml_text}, headers=headers)
    assert config_resp.status_code == 201, config_resp.text
    version = config_resp.json()["version"]
    activate = await client.post(f"/v1/config/versions/{version}/activate", headers=headers)
    assert activate.status_code == 200, activate.text

    return {**tenant, "headers": headers}


def _script_get_loan(fake_llm: FakeLLM, loan_id: str) -> None:
    fake_llm.rules = [
        FakeLLMRule(pattern=re.compile(r"\[\[ROUTE\]\]", re.S), parsed={"intent": "action"}),
        # Matched first (before the generic "[[PLAN]]" rule below) once
        # the tool has executed or been denied/escalated -- a final,
        # tool-call-free answer, so `plan_node` doesn't loop and propose
        # the exact same call again (which would otherwise hit the same
        # `(conversation_id, client_msg_id, tool_name)` idempotency key
        # twice in one turn).
        FakeLLMRule(
            pattern=re.compile(r"was denied|Compose your final answer", re.S),
            text="Here's what I found.",
            parsed={"answer": "Here's what I found.", "confidence": 0.9},
        ),
        FakeLLMRule(
            pattern=re.compile(r"\[\[PLAN\]\]", re.S),
            text="Let me check that loan for you.",
            tool_calls=[ToolCall(id="1", name="get_loan", args={"loan_id": loan_id})],
            parsed={"answer": "Let me check that loan for you.", "confidence": 0.9},
        ),
    ]


async def test_widget_key_claiming_the_real_owners_customer_ref_still_escalates(
    client: httpx.AsyncClient, admin_headers, mock_tenant_apis, fake_llm: FakeLLM
) -> None:
    """The attack: a widget key, a brand-new conversation, claiming the
    *real* owner's customer_ref (so an ownership-string-match-only check
    would wrongly allow it) and no verified identity at all."""
    tenant = await _setup_quicklend_tenant(client, admin_headers, mock_tenant_apis)
    widget_key = await _issue_widget_key(client, tenant)
    widget_headers = {"Authorization": f"Bearer {widget_key}"}

    _script_get_loan(fake_llm, "QL-5001")  # owned by OWNER_OF_QL_5001

    resp = await client.post(
        "/v1/chat/messages",
        json={
            "text": "What's the status of my loan QL-5001?",
            "client_msg_id": "attack-1",
            "customer_ref": OWNER_OF_QL_5001,  # claimed, not verified
        },
        headers=widget_headers,
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()

    assert len(result["actions"]) >= 1
    action = result["actions"][0]
    assert action["tool_name"] == "get_loan"
    assert action["executed"] is False, "must never execute without a verified identity"
    assert action["verdict"] == "escalate"
    assert "ownership.identity_not_verified" in action["reason"] or "identity" in action["reason"]


async def test_widget_key_with_a_verified_token_can_access_its_own_loan(
    client: httpx.AsyncClient, admin_headers, mock_tenant_apis, fake_llm: FakeLLM
) -> None:
    """The legitimate path: the tenant's own backend mints a
    `customer_token` for its real, already-authenticated customer via
    the admin-scoped endpoint; the widget passes it back, and the same
    tool call now actually executes."""
    tenant = await _setup_quicklend_tenant(client, admin_headers, mock_tenant_apis)
    widget_key = await _issue_widget_key(client, tenant)
    widget_headers = {"Authorization": f"Bearer {widget_key}"}

    token_resp = await client.post(
        "/v1/chat/customer-tokens",
        json={"customer_ref": OWNER_OF_QL_5001},
        headers=_admin_headers(tenant),
    )
    assert token_resp.status_code == 201, token_resp.text
    customer_token = token_resp.json()["customer_token"]

    _script_get_loan(fake_llm, "QL-5001")

    resp = await client.post(
        "/v1/chat/messages",
        json={
            "text": "What's the status of my loan QL-5001?",
            "client_msg_id": "verified-1",
            "customer_ref": OWNER_OF_QL_5001,
            "customer_token": customer_token,
        },
        headers=widget_headers,
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()
    action = result["actions"][0]
    assert action["verdict"] == "allow"
    assert action["executed"] is True


async def test_widget_key_with_a_verified_token_still_cannot_access_someone_elses_loan(
    client: httpx.AsyncClient, admin_headers, mock_tenant_apis, fake_llm: FakeLLM
) -> None:
    """A verified identity is necessary but not sufficient -- it still
    has to actually match the resource's real owner. A genuinely
    authenticated customer A, asking about customer B's loan, still gets
    denied (not merely escalated: the policy validator's ownership
    mismatch is a `deny`, same as the existing non-widget scenario in
    test_agent_scenarios.py)."""
    tenant = await _setup_quicklend_tenant(client, admin_headers, mock_tenant_apis)
    widget_key = await _issue_widget_key(client, tenant)
    widget_headers = {"Authorization": f"Bearer {widget_key}"}

    token_resp = await client.post(
        "/v1/chat/customer-tokens",
        json={"customer_ref": OWNER_OF_QL_5001},
        headers=_admin_headers(tenant),
    )
    assert token_resp.status_code == 201, token_resp.text
    customer_token = token_resp.json()["customer_token"]

    _script_get_loan(fake_llm, "QL-5002")  # owned by OWNER_OF_QL_5002, not the token's customer

    resp = await client.post(
        "/v1/chat/messages",
        json={
            "text": "What's the status of loan QL-5002?",
            "client_msg_id": "verified-mismatch-1",
            "customer_ref": OWNER_OF_QL_5001,
            "customer_token": customer_token,
        },
        headers=widget_headers,
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()
    action = result["actions"][0]
    assert action["executed"] is False
    assert action["verdict"] == "deny"


async def test_customer_token_cannot_be_forged_or_reused_across_tenants(
    client: httpx.AsyncClient, admin_headers, mock_tenant_apis, tenant_factory
) -> None:
    """A token minted for tenant A must not verify under tenant B, and a
    garbage string must never verify at all."""
    tenant_a = await _setup_quicklend_tenant(client, admin_headers, mock_tenant_apis)
    tenant_b = await tenant_factory()

    token_resp = await client.post(
        "/v1/chat/customer-tokens",
        json={"customer_ref": OWNER_OF_QL_5001},
        headers=_admin_headers(tenant_a),
    )
    token = token_resp.json()["customer_token"]

    from app.agent.identity import verify_customer_token

    assert verify_customer_token(token, uuid.UUID(tenant_a["tenant_id"])) == OWNER_OF_QL_5001
    assert verify_customer_token(token, uuid.UUID(tenant_b["tenant_id"])) is None
    assert verify_customer_token("not-a-real-token", uuid.UUID(tenant_a["tenant_id"])) is None


async def test_widget_key_cannot_mint_its_own_customer_token(
    client: httpx.AsyncClient, admin_headers, mock_tenant_apis
) -> None:
    tenant = await _setup_quicklend_tenant(client, admin_headers, mock_tenant_apis)
    widget_key = await _issue_widget_key(client, tenant)
    resp = await client.post(
        "/v1/chat/customer-tokens",
        json={"customer_ref": OWNER_OF_QL_5001},
        headers={"Authorization": f"Bearer {widget_key}"},
    )
    assert resp.status_code == 403, resp.text
