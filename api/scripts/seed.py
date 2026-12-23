"""Seeds three demo tenants via the real admin/config/tools/webhooks APIs
(not direct DB access, so this exercises the same code paths a real
operator would use). Each tenant's first admin API key is printed once --
it cannot be retrieved again afterwards (see docs/DECISIONS.md D-003).

Phase 1 extends this (append-only) to also upload each tenant's seed
documents from seed/docs/<slug>/ using that freshly-minted admin key,
exercising the real POST /v1/documents path (which enqueues
ingest_document -- a worker must be running, e.g. via `make up`, for
them to actually reach "ready").

Run via `make seed` (invoked as `uv run python scripts/seed.py` from
api/, against a running stack -- `make up` first).

Phase 2 extends this to fully configure each demo tenant: import its mock
backend's OpenAPI spec, enable + set a secret on each imported tool,
upload + activate its seed/configs/<slug>.yaml, and register a webhook
endpoint pointed at that same mock API.

Network note: this script is a plain host process talking to the API
over its published port (API_BASE_URL, default localhost:8000), but the
API *server* itself normally runs inside the `api` Compose container.
A tool-import URL or webhook URL in a request body is fetched/POSTed to
BY THE API/WORKER CONTAINER, not by this script -- so those URLs must use
the mock tenant's Compose *service* hostname and internal port 8000
(e.g. http://kapda-co-mock:8000/...), which only resolves inside the
Compose network, never `localhost:900x` (that host-published port is for
this script's own direct calls, like registering the webhook secret with
the mock API below).
"""

import mimetypes
import os
import sys
from pathlib import Path

import httpx
import yaml

API_BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8000")
PLATFORM_ADMIN_TOKEN = os.environ.get("PLATFORM_ADMIN_TOKEN", "change-me-in-env")

SEED_CONFIGS_DIR = Path(__file__).resolve().parent.parent.parent / "seed" / "configs"

# host_port: this script's own direct calls to the mock API (webhook
# secret registration). internal_host/internal_port: how the api/worker
# *containers* reach the same mock API over the Compose network.
TENANTS = [
    {
        "name": "Kapda & Co",
        "slug": "kapda-co",
        "plan": "growth",  # D2C clothing
        "internal_host": "kapda-co-mock",
        "host_port": 9001,
        "token_env": "KAPDA_CO_MOCK_TOKEN",
        "token_default": "kapda-dev-token",
    },
    {
        "name": "CareFirst Clinic",
        "slug": "carefirst-clinic",
        "plan": "pro",  # outpatient clinic
        "internal_host": "carefirst-clinic-mock",
        "host_port": 9002,
        "token_env": "CAREFIRST_CLINIC_MOCK_TOKEN",
        "token_default": "carefirst-dev-token",
    },
    {
        "name": "QuickLend",
        "slug": "quicklend",
        "plan": "enterprise",  # small-loan fintech
        "internal_host": "quicklend-mock",
        "host_port": 9003,
        "token_env": "QUICKLEND_MOCK_TOKEN",
        "token_default": "quicklend-dev-token",
    },
]

INTERNAL_PORT = 8000

# api/scripts/seed.py -> api/ -> repo root -> seed/docs/<slug>/
SEED_DOCS_ROOT = Path(__file__).resolve().parent.parent.parent / "seed" / "docs"


def _upload_seed_documents(client: httpx.Client, *, slug: str, admin_key: str) -> None:
    doc_dir = SEED_DOCS_ROOT / slug
    if not doc_dir.is_dir():
        return
    headers = {"Authorization": f"Bearer {admin_key}"}
    for path in sorted(doc_dir.iterdir()):
        if not path.is_file():
            continue
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        resp = client.post(
            "/v1/documents",
            headers=headers,
            files={"file": (path.name, path.read_bytes(), content_type)},
        )
        if resp.status_code != 202:
            print(
                f"  ! failed to upload {path.name}: {resp.status_code} {resp.text}",
                file=sys.stderr,
            )
            continue
        print(f"  uploaded {path.name} -> document {resp.json()['id']} (status: uploaded)")


def _configure_tenant(client: httpx.Client, tenant: dict, admin_key: str) -> None:
    headers = {"Authorization": f"Bearer {admin_key}"}
    internal_base = f"http://{tenant['internal_host']}:{INTERNAL_PORT}"
    token = os.environ.get(tenant["token_env"], tenant["token_default"])

    # 1. Import the mock tenant's OpenAPI spec (tools are disabled by default).
    import_resp = client.post(
        "/v1/tools/import",
        json={"url": f"{internal_base}/openapi.json", "base_url": internal_base},
        headers=headers,
    )
    import_resp.raise_for_status()
    report = import_resp.json()
    print(f"  tools imported: added={report['added']} skipped={len(report['skipped'])}")

    # 2. Enable *every* tool this tenant's config names as an action --
    # not just one representative tool (Phase 2's seed only enabled the
    # one action each tenant's `tool_to_enable` named, which is enough to
    # demo "a tool exists and can be called" but not enough for Phase 4's
    # policy validator, which needs to fetch facts through other
    # read-only tools too: e.g. Kapda's create_refund needs get_order
    # enabled as well, to check `order_delivered`/`within_days`. See
    # docs/DECISIONS.md P4-007). Same bearer token on every one -- all
    # three mock APIs accept one shared token for every endpoint.
    yaml_path = SEED_CONFIGS_DIR / f"{tenant['slug']}.yaml"
    yaml_text = yaml_path.read_text()
    config_actions = set(yaml.safe_load(yaml_text).get("actions", {}).keys())

    tools = client.get("/v1/tools", headers=headers).json()
    for tool in tools:
        if tool["name"] not in config_actions:
            continue
        client.patch(f"/v1/tools/{tool['id']}", json={"enabled": True}, headers=headers)
        client.put(f"/v1/tools/{tool['id']}/secret", json={"value": token}, headers=headers)
        print(f"  enabled + secured tool: {tool['name']}")

    # 3. Upload and activate this tenant's policy config.
    config_resp = client.post("/v1/config", json={"yaml_text": yaml_text}, headers=headers)
    config_resp.raise_for_status()
    version = config_resp.json()["version"]
    client.post(f"/v1/config/versions/{version}/activate", headers=headers).raise_for_status()
    print(f"  config: uploaded + activated version {version}")

    # 4. Register a webhook endpoint pointed at this mock API, then tell
    # the mock API the signing secret SupportDesk generated for it (the
    # two have no shared database -- see mock-tenants/*/common.py).
    webhook_resp = client.post(
        "/v1/webhooks",
        json={"url": f"{internal_base}/webhooks/supportdesk", "events": ["*"], "enabled": True},
        headers=headers,
    )
    webhook_resp.raise_for_status()
    secret = webhook_resp.json()["secret"]
    mock_admin_resp = client.post(
        f"http://localhost:{tenant['host_port']}/admin/webhook-secret",
        headers={"Authorization": f"Bearer {token}"},
        json={"secret": secret},
    )
    mock_admin_resp.raise_for_status()
    print(f"  webhook endpoint registered: {internal_base}/webhooks/supportdesk")


def main() -> None:
    with httpx.Client(base_url=API_BASE_URL, timeout=30.0) as client:
        for tenant in TENANTS:
            resp = client.post(
                "/v1/admin/tenants",
                json={"name": tenant["name"], "slug": tenant["slug"], "plan": tenant["plan"]},
                headers={"Authorization": f"Bearer {PLATFORM_ADMIN_TOKEN}"},
            )
            if resp.status_code == 409:
                print(f"-- {tenant['slug']}: already exists, skipping", file=sys.stderr)
                continue
            resp.raise_for_status()
            body = resp.json()
            print(f"\n=== {body['tenant']['name']} ({body['tenant']['slug']}) ===")
            print(f"  tenant_id: {body['tenant']['id']}")
            print(f"  admin key: {body['initial_api_key']['key']}  (shown once, store it now)")
            _upload_seed_documents(
                client, slug=tenant["slug"], admin_key=body["initial_api_key"]["key"]
            )

            _configure_tenant(client, tenant, body["initial_api_key"]["key"])

    print("\nDone. Use an admin key above with: Authorization: Bearer <key>")
    print(
        "Uploaded documents are queued for ingestion (ingest_document); "
        "check GET /v1/documents for each one's status once the worker has processed it."
    )


if __name__ == "__main__":
    main()
