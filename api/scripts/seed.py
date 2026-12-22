"""Seeds three demo tenants via the real admin API (not direct DB access,
so this exercises the same code path a real operator would use). Each
tenant's first admin API key is printed once -- it cannot be retrieved
again afterwards (see docs/DECISIONS.md D-003).

Run via `make seed` (invoked as `uv run python scripts/seed.py` from
api/, against a running API -- `make up` first).
"""

import os
import sys

import httpx

API_BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8000")
PLATFORM_ADMIN_TOKEN = os.environ.get("PLATFORM_ADMIN_TOKEN", "change-me-in-env")

TENANTS = [
    {"name": "Kapda & Co", "slug": "kapda-co", "plan": "growth"},  # D2C clothing
    {"name": "CareFirst Clinic", "slug": "carefirst-clinic", "plan": "pro"},  # outpatient clinic
    {"name": "QuickLend", "slug": "quicklend", "plan": "enterprise"},  # small-loan fintech
]


def main() -> None:
    with httpx.Client(base_url=API_BASE_URL, timeout=10.0) as client:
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

    print("\nDone. Use an admin key above with: Authorization: Bearer <key>")


if __name__ == "__main__":
    main()
