"""Seeds three demo tenants via the real admin API (not direct DB access,
so this exercises the same code path a real operator would use). Each
tenant's first admin API key is printed once -- it cannot be retrieved
again afterwards (see docs/DECISIONS.md D-003).

Phase 1 extends this (append-only) to also upload each tenant's seed
documents from seed/docs/<slug>/ using that freshly-minted admin key,
exercising the real POST /v1/documents path (which enqueues
ingest_document -- a worker must be running, e.g. via `make up`, for
them to actually reach "ready").

Run via `make seed` (invoked as `uv run python scripts/seed.py` from
api/, against a running API -- `make up` first).
"""

import mimetypes
import os
import sys
from pathlib import Path

import httpx

API_BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8000")
PLATFORM_ADMIN_TOKEN = os.environ.get("PLATFORM_ADMIN_TOKEN", "change-me-in-env")

TENANTS = [
    {"name": "Kapda & Co", "slug": "kapda-co", "plan": "growth"},  # D2C clothing
    {"name": "CareFirst Clinic", "slug": "carefirst-clinic", "plan": "pro"},  # outpatient clinic
    {"name": "QuickLend", "slug": "quicklend", "plan": "enterprise"},  # small-loan fintech
]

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


def main() -> None:
    with httpx.Client(base_url=API_BASE_URL, timeout=30.0) as client:
        for tenant in TENANTS:
            resp = client.post(
                "/v1/admin/tenants",
                json=tenant,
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

    print("\nDone. Use an admin key above with: Authorization: Bearer <key>")
    print(
        "Uploaded documents are queued for ingestion (ingest_document); "
        "check GET /v1/documents for each one's status once the worker has processed it."
    )


if __name__ == "__main__":
    main()
