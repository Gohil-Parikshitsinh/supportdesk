"""Mints the admin + widget API keys the black-box runner needs, against
a freshly seeded stack -- never imports `app/` (plain `subprocess` +
`httpx`, same as `eval/agent/runner.py`).

Why this exists: `api/scripts/seed.py` (Phase 2, not owned by this
phase) prints each tenant's admin key to stdout exactly once and never
persists it anywhere retrievable -- by design (see
docs/ARCHITECTURE.md's "the plaintext key is never retrievable again").
This script runs `make seed` as a subprocess, captures that stdout,
parses out the three admin keys, and uses each one (`POST /v1/api-keys`)
to mint a companion widget key -- so the runner can do
`POST /v1/chat/messages` with a widget key and `GET /v1/conversations`
with an admin key, exactly as docs/CONTRACTS.md's Phase 6 section
describes. Writes `eval/agent/.runtime_keys.json` (gitignored -- these
are live API keys for a dev/test stack).

Run via `python eval/agent/bootstrap.py` against an already-running,
freshly migrated stack (`make up`, no seed yet) -- idempotent only in
the sense that it always re-seeds; if the three tenants already exist
(a stack seeded earlier in this session), `make seed` reports "already
exists, skipping" for each and this script has no admin key to mint a
widget key from. In that case either re-create the stack
(`docker compose down -v && make up`) or supply keys another way.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys

import httpx

AGENT_DIR = pathlib.Path(__file__).resolve().parent
REPO_ROOT = AGENT_DIR.parent.parent
KEYS_PATH = AGENT_DIR / ".runtime_keys.json"

TENANT_BLOCK_RE = re.compile(
    r"=== .*? \((?P<slug>[a-z0-9-]+)\) ===\n"
    r"  tenant_id: (?P<tenant_id>[0-9a-f-]+)\n"
    r"  admin key: (?P<admin_key>sd_live_\S+)",
)


def _run_seed(*, api_base_url: str, platform_admin_token: str) -> str:
    env = {
        **os.environ,
        "API_BASE_URL": api_base_url,
        "PLATFORM_ADMIN_TOKEN": platform_admin_token,
    }
    result = subprocess.run(
        [sys.executable, "scripts/seed.py"],
        cwd=REPO_ROOT / "api",
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    print(result.stdout)
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        raise SystemExit(f"seed.py exited {result.returncode}")
    if "already exists, skipping" in result.stdout:
        print(
            "[bootstrap] WARNING: one or more tenants already existed -- their admin key could not "
            "be captured this run. Recreate the stack (`docker compose down -v && make up`) for a "
            "clean bootstrap.",
            file=sys.stderr,
        )
    return result.stdout


def _mint_widget_key(client: httpx.Client, *, api_base_url: str, admin_key: str) -> str:
    resp = client.post(
        f"{api_base_url}/v1/api-keys",
        json={"name": "eval-runner-widget", "admin": False},
        headers={"Authorization": f"Bearer {admin_key}"},
    )
    resp.raise_for_status()
    return resp.json()["key"]


def main() -> None:
    api_base_url = os.environ.get("EVAL_API_BASE_URL", "http://localhost:8010")
    platform_admin_token = os.environ.get("PLATFORM_ADMIN_TOKEN", "change-me-in-env")

    stdout = _run_seed(api_base_url=api_base_url, platform_admin_token=platform_admin_token)

    keys: dict[str, dict[str, str]] = {}
    with httpx.Client(timeout=30.0) as client:
        for match in TENANT_BLOCK_RE.finditer(stdout):
            slug = match.group("slug")
            admin_key = match.group("admin_key")
            widget_key = _mint_widget_key(client, api_base_url=api_base_url, admin_key=admin_key)
            keys[slug] = {
                "tenant_id": match.group("tenant_id"),
                "admin_key": admin_key,
                "widget_key": widget_key,
            }
            print(f"[bootstrap] {slug}: admin + widget key minted")

    if not keys:
        raise SystemExit(
            "No admin keys captured from `make seed` output -- see the WARNING above if tenants "
            "already existed."
        )

    KEYS_PATH.write_text(json.dumps(keys, indent=2))
    print(f"[bootstrap] wrote {KEYS_PATH} for {sorted(keys)}")


if __name__ == "__main__":
    main()
