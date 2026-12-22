# Multi-phase coordination

Tracks the three parallel phase branches, their verification status, and
merge progress into `integration`. Maintained by the master orchestration
agent only (see `prompts/master-agent-prompt.md`). Do not hand-edit from a
phase subagent.

## Status

| Phase | Branch | Worktree | Status | Round | Open issues |
|---|---|---|---|---|---|
| 0 (Foundation) | `phase-0` | (main checkout) | DONE | - | None. Re-verified: 14/14 pytest pass, `make up`/`make seed` clean, CI config present. |
| 1 (Retrieval) | `phase-1-retrieval` | `../supportdesk-phase-1` | REPORTED, VERIFYING | 0 | Subagent reported done (49/49 tests claimed); independent verification in progress |
| 2 (Config + tools) | `phase-2-config-tools` | `../supportdesk-phase-2` | **PASS** | 0 | Independently re-verified, see below |
| 3 (Frontend) | `phase-3-frontend` | `../supportdesk-phase-3` | IN PROGRESS | 0 | Subagent launched, no DB needed (mocks), uses alternate vite port 5174 |

All three launched in parallel after all: each phase's own dev/test
Postgres+Redis use disjoint ports (Phase 2 keeps the docker-compose.yml
defaults 5432/6379 since it's also editing that file; Phase 1 uses
standalone containers on 5433/6380; Phase 3 needs no database). This
avoids the port collision that running all three against the same
docker-compose.yml ports simultaneously would cause, while still getting
real parallelism instead of the slower sequential fallback.

## Environment constraints noted up front

- This sandbox's network allowlist does **not** include `huggingface.co`
  or any Hugging Face Hub CDN host. Phase 1's fixed choice of
  `sentence-transformers` + `BAAI/bge-m3` / `BAAI/bge-reranker-v2-m3`
  downloaded from the Hub at runtime will not be reachable here. Per the
  Phase 1 prompt's own guardrail ("If a model cannot be downloaded ...
  record the problem in DECISIONS.md and stop to report it, rather than
  silently switching models"), the Phase 1 subagent is instructed to
  attempt the real download first, and if blocked, keep the
  `EmbeddingProvider`/`Reranker` interfaces exactly as specified, record
  the exact network error in `docs/DECISIONS.md` (P1- prefix), and report
  the real model path as blocked rather than silently substituting a
  different model -- `make eval-retrieval`'s "real numbers" requirement
  may not be achievable in this sandbox as a result. This is logged here
  in advance so it isn't mistaken for the subagent failing to follow
  instructions.
- Docker image pulls must use `mirror.gcr.io/<image>` rather than bare
  Docker Hub references (anonymous-pull rate limiting observed on
  `registry-1.docker.io` in this sandbox) -- see `docs/DECISIONS.md`
  D-004. All three subagents are told this.
- `docker build` needs the optional `BUILD_HTTPS_PROXY` build-arg /
  `build-proxy-ca.cr[t]` mechanism already in the committed Dockerfiles
  (D-008) to succeed in this sandbox; it's a no-op outside it.

## Merge order (fixed)

`phase-0` -> `integration` (done, this branch) -> `phase-2-config-tools`
-> `phase-1-retrieval` -> `phase-3-frontend`.

## Log

- Created `phase-0` (= tip of Phase 0 work) and `integration` (from
  `phase-0`) branches. Added `prompts/` (master + 3 phase prompts) to
  `phase-0` before branching so every worktree can read them.

## Phase 2 verification (PASS) -- round 0

Re-verified independently, not taken on the subagent's word:

- **Scope check**: `git diff phase-0...origin/phase-2-config-tools --stat`
  -- 64 files, no Phase 0 migration touched (new migration
  `8ea5627d6fd5` only), no `prompts/` edits. Four files touched outside
  the literal allowed-globs list: `api/app/core/{redis.py,
  celery_client.py}` (new, small, well-justified -- a shared Redis client
  for the config cache, and an API-side Celery task enqueuer that
  deliberately does NOT import the worker package to avoid a reverse
  dependency), `api/app/main.py` and `api/app/models/__init__.py` (minimal
  router/model registration, unavoidable for any new router/model).
  Low merge-conflict risk, noted for the Phase 1 merge since Phase 1's
  own report also mentions touching `api/app/core/config.py` and
  `api/app/main.py`.
- **Lint/typecheck/tests**, run myself in the worktree: `ruff check`
  clean (api + worker), `mypy app` / `mypy worker` -- "Success: no issues
  found" (64 / 5 files), `uv run alembic upgrade head` -> single head
  `8ea5627d6fd5`, `uv run pytest -v` -> **54 passed** (0 skipped).
- **Clean `docker compose down -v && make up && make seed`**: built all 6
  images (api, worker, web, 3 mock-tenant APIs) with the sandbox's
  build-proxy workaround, `docker compose up -d` -> all 8 services
  healthy, `make seed` -> 3 tenants created, each with tools
  imported+enabled+secret set, config uploaded+activated, webhook
  registered.
- **Specific DoD items, verified live (not just via pytest)**:
  - `call_tool` against the real `kapda-co-mock` container: `create_refund`
    -> HTTP 201 with a real refund id; `get_order` (imported but left
    disabled) -> raises `ToolDisabledError`, confirmed via direct Python
    call inside the running `api` container.
  - Webhook test-ping -> delivery status `delivered` on first attempt,
    confirmed via `GET /v1/webhooks/{id}/deliveries`.
  - Signature verification against the **real** `kapda-co-mock` container,
    decrypting the actual stored Fernet-encrypted secret to build
    signatures myself (bypassing the app entirely): a fresh, correctly-signed
    request -> `200 {"received": true}`; the same body with a signature over
    a 10-minutes-stale timestamp -> `401 "timestamp outside tolerance
    (stale or replayed)"`; a forged `v1` value -> `401 "signature
    mismatch"`.
  - Exactly one active config per tenant: created a second config version,
    activated it, confirmed via `GET /v1/config/versions` that exactly 1 of
    2 versions has `is_active: true` (the new one; the old one was
    auto-deactivated).
  - Secret-leak and cross-tenant tests: `test_secret_leak.py`,
    `test_phase2_tenant_isolation.py` both pass.
- **Contract check** (against the Phase 3 prompt's pending-endpoint spec,
  since Phase 3's own `pending.ts` isn't available to compare against yet
  -- still building in parallel): spot-checked `ConfigValidateResponse`
  (`{valid, errors[{path,line,message}], warnings[]}`) and
  `ToolImportResponse` (`{added, changed, removed, skipped}`) directly in
  the regenerated `api/openapi.json` -- both match the contract exactly,
  field names included.
- **Generated-file freshness**: regenerated `api/openapi.json` and
  `web/src/api/schema.d.ts` myself and diffed against the committed
  versions -- both byte-identical (fresh).

No issues found that need a fix round. Phase 2 is **PASS**, round 0.
