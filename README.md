# SupportDesk

A multi-tenant AI customer-support agent SaaS. Businesses ("tenants")
upload policy documents and define tone, permitted actions, refund limits
and escalation rules in YAML; an AI agent answers their customers with
citations and calls the tenant's backend APIs under a policy validator.

**This repository currently implements Phase 0 only: the foundation.**
Schema, tenant isolation, auth, API contracts, a typed frontend skeleton,
and the dev/CI pipeline. There is no agent, retrieval, ingestion, LLM
calls, or real product UI yet -- see `docs/ARCHITECTURE.md` for the full
scope statement and `docs/CONTRACTS.md` for the message contracts later
phases will use.

## Repository layout

```
api/            FastAPI app (app/core, app/db, app/models, app/schemas,
                app/routers, app/services), Alembic migrations, pytest suite
worker/         Celery app skeleton + tenant-context helper (no real tasks yet)
web/            Vite + React + TypeScript (strict) frontend
mock-tenants/   Placeholder for Phase 1+ sample tenant fixtures
infra/postgres/ Bootstrap SQL: pgvector extension + the two DB roles
docs/           ARCHITECTURE.md, DECISIONS.md, CONTRACTS.md
docker-compose.yml, Dockerfile, web/Dockerfile, Makefile, .env.example
```

## Setup

Prerequisites: Docker, `uv` (Python), `pnpm` (Node 22+).

```bash
cp .env.example .env          # adjust PLATFORM_ADMIN_TOKEN etc. if you like
make up                       # builds & starts postgres, redis, api, worker, web
make seed                     # creates 3 demo tenants, prints each one's admin key once
```

- API: http://localhost:8000 (`/health`, `/ready`, `/docs`)
- Web: http://localhost:5173
- `make seed`'s printed admin key (`sd_live_...`) is shown **once** --
  paste it into the web UI's "API key" field, or use it directly:
  `curl -H "Authorization: Bearer <key>" http://localhost:8000/v1/me`

For local (non-Docker) development, `api/.env` and `uv sync` at the repo
root (a uv workspace: `api` + `worker`) set up a venv that runs both
against the same `postgres`/`redis` ports docker-compose exposes to the
host, so `cd api && uv run pytest` works whether or not you also use
`make up`.

## Commands

| Command | What it does |
|---|---|
| `make up` | `docker compose up -d --build` |
| `make down` | `docker compose down` |
| `make migrate` | Runs Alembic migrations (host-side, against the exposed Postgres port) |
| `make test` | `cd api && uv run pytest` -- real Postgres/Redis required (`make up` first) |
| `make lint` | ruff (api, worker) + oxlint (web) |
| `make typecheck` | mypy --strict (api, worker) + `tsc -b` (web) |
| `make gen-api` | Regenerates `api/openapi.json`, then `web/src/api/schema.d.ts` from it |
| `make seed` | Creates the 3 demo tenants via the real admin API (idempotent) |
| `make logs` | Tails all compose service logs |

## How tenant isolation works

Every tenant-owned table (`api_keys`, `documents`, `chunks`, `tools`,
`conversations`, `messages`, `actions`, `handoffs`, `webhook_endpoints`,
`webhook_deliveries`, `audit_log`, `usage_events` -- everything except
the root `tenants` table) has:

- `tenant_id UUID NOT NULL`, and
- `ROW LEVEL SECURITY` **enabled and forced**, with one policy:
  `tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid`.

Two Postgres roles exist: `supportdesk_owner` (owns every table, runs
migrations, has `BYPASSRLS` -- used only by Alembic and one narrow
`SECURITY DEFINER` function, never to serve a request) and
`supportdesk_app` (used by the API and worker; **no** `BYPASSRLS`, not
the owner of anything). Because RLS is `FORCE`d, even `supportdesk_owner`
would be blocked by it on an ordinary query -- the only way across that
boundary is the function below.

On every authenticated request, a FastAPI dependency
(`app/core/auth.py::get_current_auth`) hashes the bearer key (SHA-256),
calls `resolve_api_key(key_hash)` -- a `SECURITY DEFINER` SQL function
that is the *one* place allowed to look up a key before any tenant is
known -- and then runs `SELECT set_config('app.tenant_id', <tenant_id>,
true)` (`SET LOCAL` semantics: cleared automatically when the
transaction ends, so it can never leak across requests that share a
pooled connection). Every query after that point is implicitly filtered
by RLS; application code never adds its own `WHERE tenant_id = ...` --
the database is the enforcement boundary. The Celery worker's
`with_tenant_context` decorator does the same thing from a task's
`tenant_id` payload field.

This is proven against a real Postgres container (never mocked) in
`api/tests/`:
`test_tenant_isolation.py` (tenant A cannot read tenant B's rows),
`test_rls_raw_sql.py` (the app role with no `app.tenant_id` set gets zero
rows from every tenant table -- including right after a connection was
previously used for a different tenant, a real Postgres quirk worked
around in the RLS policy itself; see `docs/DECISIONS.md` D-005), and
`test_auth.py`/`test_api_key_hashing.py` (revoked keys, scope checks,
keys stored only as SHA-256 hashes). Full reasoning:
`docs/ARCHITECTURE.md` ("Tenant isolation model") and `docs/DECISIONS.md`
(D-001 through D-005).

## Phase 2: Config + tools

Adds on top of Phase 0: versioned YAML tenant configuration, three mock
tenant backend APIs, OpenAPI-based tool import with encrypted secrets, a
tool HTTP client (`call_tool`), and signed webhooks with retries. See
`docs/ARCHITECTURE.md`'s "Phase 2" section for the service layout and
`docs/CONTRACTS.md`/the OpenAPI doc for the exact endpoints.

- `SECRETS_KEY` (`.env`) is the Fernet key tool/webhook secrets are
  encrypted at rest with. The committed default is a real, working
  (but obviously not secret) dev-only key -- generate your own for
  anything beyond local dev:
  `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
- `mock-tenants/<tenant>/` are three small standalone FastAPI apps (no
  `uv`/workspace dependency on `api/`) simulating each demo tenant's own
  backend: `kapda-co` (orders/refunds/exchanges), `carefirst-clinic`
  (appointments), `quicklend` (loans/EMI/KYC). Each runs as its own
  Compose service (`kapda-co-mock`, `carefirst-clinic-mock`,
  `quicklend-mock`, ports 9001-9003) with Bearer auth, seeded fake data,
  `Idempotency-Key` support, and a `POST /webhooks/supportdesk` endpoint
  that verifies SupportDesk's webhook signature and rejects a replayed
  (>5 min old) timestamp.
- `make seed` now fully configures all three demo tenants: imports each
  mock API's OpenAPI spec (tools are disabled by default -- see
  `POST /v1/tools/import`), enables + sets a secret on one representative
  tool per tenant, uploads + activates `seed/configs/<slug>.yaml`, and
  registers + tests a webhook endpoint pointed at that tenant's own mock
  API.
- Tool secrets and webhook signing secrets are encrypted with Fernet and
  never returned by any endpoint (only the last 4 characters, for
  operator recognition -- see `api/tests/test_secret_leak.py`).

## Design decisions & architecture

See `docs/ARCHITECTURE.md` for the full system design and
`docs/DECISIONS.md` for every non-obvious choice made along the way
(including environment-specific workarounds needed to validate this
in a network-restricted sandbox, each marked as such).
