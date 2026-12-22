# SupportDesk

A multi-tenant AI customer-support agent SaaS. Businesses ("tenants")
upload policy documents and define tone, permitted actions, refund limits
and escalation rules in YAML; an AI agent answers their customers with
citations and calls the tenant's backend APIs under a policy validator.

**This `integration` branch merges Phases 0-3**: Phase 0 (foundation:
schema, tenant isolation, auth, API contracts, dev/CI pipeline), Phase 1
(retrieval: document upload/ingestion, chunking, embeddings, hybrid
search with reranking, citations), Phase 2 (config + tools: versioned
YAML tenant config, three mock tenant backend APIs, OpenAPI tool import,
signed webhooks), and Phase 3 (frontend: the full admin dashboard, handoff
inbox, chat playground, and an embeddable widget) -- see each phase's
section below. There is still no agent loop or real LLM calls (Phase 4+);
the frontend's conversations/handoffs/usage screens and the chat widget
still run against mocks for that reason (see `docs/COORDINATION.md` for
exactly which contract fields are still mocked-vs-real and why).
`docs/ARCHITECTURE.md` has the full scope statement per phase and
`docs/CONTRACTS.md` the message contracts later phases will use.

## Repository layout

```
api/            FastAPI app (app/core, app/db, app/models, app/schemas,
                app/routers, app/services incl. documents/ingestion/retrieval),
                Alembic migrations, pytest suite
worker/         Celery app: tenant-context helper, ingestion pipeline
                (worker/ingestion/), real embedding/reranker models (worker/ml/)
web/            Vite + React + TypeScript (strict) frontend
mock-tenants/   Placeholder for Phase 1+ sample tenant fixtures
seed/docs/      Phase 1 seed policy documents per demo tenant (`make seed` uploads them)
eval/retrieval/ Phase 1 retrieval evaluation set + harness (`make eval-retrieval`)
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
| `make seed` | Creates the 3 demo tenants via the real admin API (idempotent), then uploads each tenant's `seed/docs/` files |
| `make logs` | Tails all compose service logs |
| `make eval-retrieval` | Runs `eval/retrieval/questions.yaml` against a fresh set of ingested tenants and writes `eval/retrieval/report.md` (recall@4, MRR) |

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

## Phase 1: Retrieval

Businesses upload policy documents (PDF/DOCX/HTML/Markdown/plain text,
max 20 MB) which are parsed, chunked by heading (~500 tokens, 15%
overlap, sentence-safe), embedded, and made searchable with hybrid
(lexical + vector) retrieval and reranking -- the foundation the Phase 4
agent will answer customer questions with, citations included.

- `POST /v1/documents` (multipart, admin-scope key) -> `202` with
  `{id, filename, status: "uploaded"}`; enqueues the `ingest_document`
  Celery task. `GET /v1/documents` (paginated), `GET`/`DELETE
  /v1/documents/{id}`. Re-uploading a filename that already exists for a
  tenant replaces it in place (old chunks are dropped, new ones take
  their place) rather than creating a duplicate.
- The ingestion task parses the file (PyMuPDF for PDF, keeping page
  numbers; python-docx; BeautifulSoup for HTML; plain read for
  md/txt), chunks it by heading path, embeds each chunk, and inserts
  `chunks` rows (`section`, `page`, 1024-dim `embedding`), or marks the
  document `failed` with a readable error (never crashes the worker).
- `POST /v1/retrieval/search` (admin-scope only -- widget keys get
  `403`) is a "search playground": runs Postgres full-text search
  (`'simple'` config, so Hindi/Gujarati tokens aren't stemmed away) and
  pgvector HNSW cosine search concurrently, fuses them with Reciprocal
  Rank Fusion (k=60), reranks the result, and returns cited chunks
  (`"Refund Policy §3.2, p.4"`-style labels). The underlying
  `app.services.retrieval.service.search()` function is what the Phase 4
  agent will call directly, in-process.
- Everything above is RLS-tenant-scoped like every other table (see
  "How tenant isolation works") -- proven in `api/tests/` with a test
  where tenant A searches for text that exists only in tenant B's
  documents and gets zero results.
- `BAAI/bge-m3` (embeddings) and `BAAI/bge-reranker-v2-m3` (reranker)
  are the fixed model choices, behind `EmbeddingProvider`/`Reranker`
  interfaces so a different provider can be swapped in by config; tests
  and CI always use deterministic fakes, never a downloaded model (see
  `docs/DECISIONS.md` P1-001 for why this sandbox's own
  `eval/retrieval/report.md` run also had to use the fakes).
- `seed/docs/<tenant>/` has 3-4 realistic policy documents per demo
  tenant (`kapda-co`, `carefirst-clinic`, `quicklend`), at least one PDF
  each with numbered sections; `make seed` uploads them after creating
  each tenant. `eval/retrieval/questions.yaml` (30 questions, 10 per
  tenant, including Hindi/Hinglish/Gujarati ones) and `make
  eval-retrieval` measure recall@4/MRR against them.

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

<!-- Phase 3 -->

## Phase 3: Frontend (dashboard, handoff inbox, chat playground, widget)

This phase builds the React dashboard (`web/`) and an embeddable chat
widget (`widget/`, new), against the real Phase 0 API for `/health`,
`/ready`, `/v1/me` and `/v1/api-keys`, and against typed MSW mocks for
everything Phase 1/2/4/5 haven't merged yet. See `docs/DESIGN.md` for
the full design plan, `docs/screenshots/` for every screen in light and
dark mode, and `docs/DECISIONS.md` (P3-001 onward) for the reasoning.

### Running the dashboard

```bash
cd web
pnpm install
pnpm dev            # http://localhost:5173 -- VITE_USE_MOCKS=true by default (web/.env)
```

With `VITE_USE_MOCKS=true` (the committed default), the whole dashboard
works standalone -- no `make up`, no database, no running `api/` --
including `/health`/`/v1/me`/`/v1/api-keys`, which are mocked too for
this convenience (MSW intercepts the network either way; nothing in the
app's own code is mock-aware). Sign in with one of the three demo
tenants' admin keys:

```
sd_live_demo_kapda_co_0000000000
sd_live_demo_carefirst_0000000000
sd_live_demo_quicklend_0000000000
```

### Switching to a real backend as phases merge

Each pending group has its own flag, independent of the others, so one
backend phase can merge and go live without waiting for the rest
(`web/.env.example` lists them all):

```bash
# e.g. Phase 2 (config/tools/webhooks) has merged; point just that group
# at the real api/ (make up it first) while everything else stays mocked:
VITE_USE_MOCKS=true
VITE_USE_MOCKS_CONFIG=false
VITE_USE_MOCKS_TOOLS=false
VITE_USE_MOCKS_WEBHOOKS=false
```

Once every group is real, set `VITE_USE_MOCKS=false` and remove the
per-group overrides.

### Testing

```bash
cd web
pnpm run test          # Vitest: component/hook unit tests
pnpm run lint           # oxlint
pnpm run typecheck      # tsc -b
pnpm run build          # tsc -b && vite build
pnpm run e2e            # Playwright smoke + accessibility (builds + previews
                        #   web on :4173 and the widget demo on :4174 for you)
pnpm run screenshots    # regenerates docs/screenshots/
```

### The embeddable widget

```bash
cd widget
pnpm install
pnpm run build   # dist/widget.js -- single script, ~4.3 KB gzipped (budget: 60 KB)
pnpm run size     # enforces the budget
pnpm run serve:demo   # http://localhost:4174/demo.html -- a fake storefront with
                      #   the widget installed via data-mock="true" (no backend needed)
```

A real install drops `data-mock` and uses a public widget key:
`<script src=".../widget.js" data-key="sd_pub_..." data-api-base="https://your-tenant.example.com"></script>`.
Never put an admin key (`sd_live_...`) on a public page -- only
`sd_pub_...` widget keys, which the dashboard's API keys screen issues.
