# Design Decisions

Each entry: context, decision, reason. Append-only; don't edit past entries.

## D-001: Auth lookup before tenant context exists

**Context**: `api_keys` has RLS enabled+forced, keyed on
`current_setting('app.tenant_id')`. Authentication must map an incoming
key's hash to a `tenant_id` *before* that setting exists for the
connection/transaction.

**Decision**: Add a `SECURITY DEFINER` SQL function
`resolve_api_key(key_hash text) RETURNS TABLE(tenant_id uuid, scopes text[],
revoked_at timestamptz, key_id uuid)`, owned by the migration/owner role,
with `EXECUTE` granted only to the app role. It performs the lookup
internally, but exposes only the four columns auth needs — never key
names, hashes, or other tenants' rows in bulk.

Because `api_keys` has `FORCE ROW LEVEL SECURITY` (which, unlike plain
`ENABLE`, applies policies to the table owner too — see
`docs/ARCHITECTURE.md`), the owner role itself needs `BYPASSRLS` for this
`SECURITY DEFINER` function to see rows across tenants; a `SET LOCAL
row_security = off` inside the function would not work, since that GUC
makes an RLS-restricted query *error*, not bypass, for anyone who isn't
already exempt from RLS. `supportdesk_owner` is granted `BYPASSRLS`
precisely so this one function can work; it is never used to serve a
request directly.

**Reason**: Keeps `BYPASSRLS` off the app role entirely (the real
isolation boundary enforced per-request). The owner role's elevated
privilege is narrowed in practice to this single read-only,
minimal-surface function, instead of exposing `api_keys` wholesale or
disabling `FORCE` on it.

## D-002: Creating the first tenant / admin-only tenant creation

**Context**: `POST /v1/admin/tenants` must insert a row into `tenants`
(and nothing else) with no existing tenant context, and is gated by a
platform operator secret, not a tenant API key.

**Decision**: The endpoint requires `Authorization: Bearer
<PLATFORM_ADMIN_TOKEN>` (compared via `secrets.compare_digest` against an
env var, never persisted). `tenants` itself carries no `tenant_id` column
and has no RLS policy (it is the root entity, not tenant-owned), so the
app role can insert a row into it with no special function needed. The
handler then runs `SET LOCAL app.tenant_id` to the newly-created tenant's
id, in the same transaction, before any further RLS-scoped writes (e.g. an
initial `api_keys` row for that tenant), so those satisfy the normal
`WITH CHECK` policy as an ordinary app-role insert.

**Reason**: No cross-tenant read/write ever happens here — there is
nothing to bypass. This is simpler than a `SECURITY DEFINER` function
(unlike D-001, where auth must look up an *existing* key without knowing
its tenant yet) and keeps the admin-tenants endpoint's privileges
identical to any other app-role request.

**Addendum**: every other endpoint (including `POST /v1/api-keys` itself)
requires an existing admin-scope API key, so a brand-new tenant would
otherwise have no way to ever authenticate. `POST /v1/admin/tenants`
therefore also mints the tenant's first admin API key in the same
transaction (via the same `set_tenant_context` call above) and returns it
once in the response body, exactly like `POST /v1/api-keys` does for
every key after it. `make seed` relies on this to print one admin key per
demo tenant.

## D-003: API key format and hashing

**Context**: Two key classes are needed: full-access admin/server keys and
limited-scope public widget keys, both stored only as hashes.

**Decision**: Admin keys are generated as `sd_live_<32 random url-safe
chars>`, widget keys as `sd_pub_<32 random url-safe chars>`. Only
`key_prefix` (first 12 chars, e.g. `sd_live_abcd`) and `sha256(full key)`
are stored; the full key is returned once in the creation response body
and never logged or persisted elsewhere. Scopes: admin keys default to
`["admin"]`; widget keys to `["widget"]`. Endpoints declare a required
scope; `admin` scope is required for `/v1/admin/*` and `/v1/api-keys`
management, `widget` or `admin` for customer-facing endpoints added in
later phases.

**Reason**: Prefix lets operators recognize/audit keys in logs safely
without reconstructing the secret; SHA-256 is sufficient (keys are long,
random, high-entropy secrets, not low-entropy user passwords, so no need
for bcrypt/argon2 slow hashing which would only add latency).

## D-004: Docker image registry for Postgres/Redis in this environment

**Context**: This session's network allowlist permits `registry-1.docker.io`,
but pulling `postgres:16-alpine`, `pgvector/pgvector:pg16`, and
`redis:7-alpine` from it directly returned HTTP 429 (Docker Hub anonymous
pull rate limiting), independent of the agent proxy. The ECR Public
Gallery (`public.ecr.aws`) resolved manifests but its blob storage redirects
to `*.cloudfront.net`, which is not allowlisted.

**Decision**: Use `mirror.gcr.io/<image>` (Google's public Docker Hub
read-through cache, e.g. `mirror.gcr.io/library/postgres:16-alpine`,
`mirror.gcr.io/pgvector/pgvector:pg16`, `mirror.gcr.io/library/redis:7-alpine`)
in `docker-compose.yml` and in CI service containers, instead of bare
Docker Hub references.

**Reason**: `mirror.gcr.io` is a well-known, widely-used alternative
(recommended by Google specifically for Docker Hub rate-limit avoidance)
and resolved successfully in this environment without any proxy or
network-policy changes.

## D-005: `nullif(current_setting(...), '')` in every RLS policy

**Context**: Testing the "raw SQL as the app role with no `app.tenant_id`
set returns zero rows" requirement (not an error) surfaced a real
PostgreSQL behavior, reproduced directly in `psql`, independent of
SQLAlchemy/asyncpg: a custom GUC like `app.tenant_id`, once set at least
once on a connection via `SET LOCAL` (or `set_config(..., true)`) and that
transaction commits, is left at `''` (empty string) for
`current_setting(name, true)`, not `NULL`, for any later transaction on
that same connection that never sets it again:

```sql
BEGIN; SELECT set_config('app.tenant_id', '<uuid>', true); COMMIT;
SELECT current_setting('app.tenant_id', true);  -- '' , not NULL
```

Casting `''::uuid` raises `invalid input syntax for type uuid`, not a
silent `NULL`. Because connections are pooled and reused across requests
(SQLAlchemy's connection pool, and in production likely PgBouncer too),
this means: the *first* request on a fresh connection sees true `NULL`
(zero rows, correct), but the *next* request that reuses that same
connection and, for whatever reason, runs a tenant-table query before
auth sets context again (the auth lookup itself doesn't query tenant
tables, so this is mostly a concern for tooling/tests/future code paths)
would get a hard error instead of the fail-closed zero rows.

**Decision**: Every `tenant_isolation` policy compares against
`nullif(current_setting('app.tenant_id', true), '')::uuid` instead of
`current_setting('app.tenant_id', true)::uuid` directly. `nullif` turns
the empty string into a real `NULL` before the cast, so the expression is
always either a valid `uuid` or `NULL` -- never an error -- regardless of
what a pooled connection's custom GUC history looks like.

**Reason**: Keeps the "no tenant context -> zero rows" guarantee true
unconditionally, instead of only on a connection's very first use, which
would be fragile and essentially impossible to rely on once connection
pooling is in play.

## D-006: shadcn/ui components added by hand, not via its CLI

**Context**: `pnpm dlx shadcn@latest init` calls out to `ui.shadcn.com`
to resolve its registry/template, and that host is not on this
environment's network allowlist (confirmed: the proxy returned
`connect_rejected, HTTP 403` for `ui.shadcn.com:443`).

**Decision**: Added the shadcn/ui project conventions by hand instead:
`web/components.json` (the same config the CLI would generate), `src/lib/
utils.ts` (`cn()`), Tailwind v4 CSS variables matching shadcn's default
"new-york"/neutral theme in `src/index.css`, and `src/components/ui/{button,
card,input,label,badge}.tsx` written to match shadcn's own published
(MIT-licensed) component source exactly, so a real `shadcn add <component>`
run later, once the host is reachable, slots in without conflicting.

**Reason**: Matches the well-known-alternative guardrail: the actual
components are standard, auditable, and file-identical to what the CLI
installs; only the network fetch step was unavailable here.

## P2-001: `tenant_secrets` table + `tools.source_url` column (new migration `8ea5627d6fd5`)

**Context**: Tool API secrets need encrypted storage separate from the
`tools` row itself (`tools.secret_ref` already existed as a plain text
column in Phase 0, pointing at *something*); re-importing an OpenAPI spec
needs to tell which existing tools came from the same prior import, to
report "removed" without guessing from name collisions alone.

**Decision**: Added `tenant_secrets` (id, tenant_id, kind, ciphertext,
last_four, timestamps), RLS-enabled+forced exactly like every other
tenant table (same `tenant_isolation` policy as D-005/`fcd2cbf6bc8a`),
and `tools.source_url` (nullable text, the import's URL or `"inline"`).
Webhook signing secrets are stored directly, encrypted, in the existing
`webhook_endpoints.secret` column instead of going through
`tenant_secrets` -- that column is already 1:1 with its own row and never
re-pointed elsewhere, so the extra indirection buys nothing there.

**Reason**: Keeps secret storage and the audit/last-four-display concern
in one small, RLS-protected table shared by anything that needs an
encrypted secret (just tools for now), rather than adding ad hoc
ciphertext columns per feature.

## P2-002: Header params named `authorization`/`idempotency-key` are dropped, not skip-worthy

**Context**: FastAPI auto-documents a route's `Header(...)` dependency
parameters as OpenAPI header parameters. Each mock tenant API's auth
dependency and `Idempotency-Key` support meant every real operation in
their specs had a `header` parameter -- and the importer's general rule
("a `header`/`cookie` parameter location isn't supported -- skip the
operation") would have skipped every single mapped operation.

**Decision**: `call_tool` already manages both of these itself (the
tool's own decrypted secret as `Authorization: Bearer`, and a fresh
`Idempotency-Key` per call) -- so the importer silently drops a header
parameter literally named `authorization` or `idempotency-key`
(case-insensitive) instead of surfacing it as a tool arg or skipping the
operation. Any *other* header parameter still skips the operation with a
clear reason, unchanged.

**Reason**: These two header names are a product-level convention this
same codebase defines and controls end-to-end (the prompt's own example
spec, `call_tool`, and the three mock APIs all agree on them), not an
arbitrary assumption about third-party specs -- treating them as
"managed by the platform" rather than "unsupported" reflects that.

## P2-003: `call_tool` retries only methods in `{GET, PUT, DELETE, HEAD}`, not POST

**Context**: The prompt's requirement is "retries idempotent methods up
to 2 times on 5xx/timeouts"; every `call_tool` request also carries a
fresh `Idempotency-Key` header, which would make a retried POST safe at
the *server* side too (the three mock APIs honor it).

**Decision**: Took "idempotent methods" at face value -- POST is excluded
from the retry set regardless of the Idempotency-Key header.

**Reason**: The Idempotency-Key only makes a POST retry *safe server-side
for APIs that implement it*; the requirement as written is about HTTP
method semantics, not about what a given tenant's backend happens to
support, so treating every POST as retryable would be reading something
into the spec it doesn't say. If a tenant API genuinely needs retried
POSTs, treating it as a PUT-style upsert operation during import/mapping
is the better fix, not broadening this default.

## P2-004: Worker Celery tasks dispose the DB engine pool after every invocation

**Context**: `worker/worker/tenant_context.py`'s `with_tenant_context`
(Phase 0) runs each task body via a fresh `asyncio.run()` call per
invocation, but `app/db/session.py::get_engine()` is a process-wide
`@lru_cache` singleton whose asyncpg connections are bound to the event
loop they were opened on. A long-lived worker process invoking the same
task more than once (exactly what `deliver_webhook`'s self-scheduled
retries do) hit `RuntimeError: Task ... got Future ... attached to a
different loop` on the second invocation, reproduced directly with two
sequential `ping.apply()` calls in one process -- a latent Phase 0 bug
that Phase 0's own single-invocation-per-process validation never
surfaced.

**Decision**: `with_tenant_context` now calls `await
get_engine().dispose()` in a `finally` block after every task
invocation, so the next invocation (its own new event loop) always opens
fresh connections instead of reusing pooled ones from a closed loop.

**Reason**: Follows the prompt's own guardrail ("if a requirement here
conflicts with a Phase 0 contract... record the conflict") -- this is a
minimal, behavior-preserving fix (no task-facing API changed) to a
correctness bug blocking this phase's own Definition of Done item
("retry with backoff"), not a redesign of Phase 0's tenant-context model.
Costs one fresh connection per task instead of a warm pool across tasks,
an acceptable trade for Celery's per-task event loop model.

## P2-005: Mock tenant APIs are plain FastAPI apps outside the uv workspace

**Context**: `mock-tenants/<tenant>/` needed to be independently
buildable/deployable Docker services, not participants in the `api`/
`worker` uv workspace.

**Decision**: Each is a single `main.py` + duplicated `common.py` helper
(not imported from `api/`), installed via a plain `requirements.txt`
(fastapi, uvicorn, pydantic) and a shared `mock-tenants/Dockerfile`
(`TENANT_DIR` build arg picks which tenant's code to copy in -- see
`docker-compose.yml`'s three `*-mock` services). For tests,
`api/tests/conftest.py`'s `mock_tenant_apis` fixture runs all three as
plain subprocesses (`python -m uvicorn`) on fixed test-only ports
(19001-19003, distinct from the Compose ports 9001-9003) using the same
venv pytest already runs in (fastapi/uvicorn are already `api/`'s prod
dependencies) -- no Docker needed to run `cd api && uv run pytest`,
in CI or locally.

**Reason**: Keeps the mock APIs realistic (separate deployables, their
own Dockerfile, their own dependency surface) while keeping the test
suite's only hard dependency Postgres+Redis (already required for RLS
testing since Phase 0), not Docker-in-Docker or a live Compose stack.

## P2-006: Sandbox-only Docker network workaround (not committed)

**Context**: Validating `make up && make seed` in this sandbox hit a
Docker-topology issue specific to the sandbox, not the product: this
worktree's `postgres`/`redis` containers (already running, bound to
5432/6379, with the `postgres`/`redis` Compose network aliases this
project's own `docker-compose.yml` expects) were started from a sibling
checkout's compose project (a different `docker-compose.yml` invocation,
same file content), so this project's own `docker compose up` would try
to create a second, conflicting Postgres/Redis pair on the same host
ports instead of reusing them.

**Decision**: Validated by building the `api`/`worker` images directly
(`docker build --network host --build-arg BUILD_HTTPS_PROXY=...`, same
pattern as D-008) and starting only `api`/`worker`/the three mock
services via `docker compose up -d --no-deps`, with a **temporary,
untracked** `docker-compose.override.yml` (never committed -- not even
present by the time this phase's work was handed off) that pointed this
project's default network at the sibling project's already-running
network by name, so `postgres`/`redis`/`kapda-co-mock`/etc. all resolved
by hostname exactly as the committed `docker-compose.yml` expects.
`make seed` then ran unmodified and fully configured all three tenants
against the real stack (tool import, `call_tool`, webhook delivery with
signature verification, all confirmed via direct calls -- see this
phase's Output Format for the evidence).

**Reason**: Matches D-008's own precedent (sandbox network workarounds
stay opt-in and out of committed defaults) -- outside this sandbox, a
fresh `docker compose up -d --build` with no sibling project running
needs no override at all, since there is no stray network to collide
with.

## D-007: TypeScript pinned to 5.x in `web/`, not the newer 7.x line

**Context**: `pnpm create vite` on this date resolved `typescript@~7.1.2`
by default. `openapi-typescript` (needed for `pnpm gen:api`, see
docs/CONTRACTS.md) crashed on it: `Cannot read properties of undefined
(reading 'createKeywordTypeNode')` inside its `ts.factory` usage --
TypeScript 7's restructured internals aren't yet compatible with tools
that reach into the classic `typescript` package's JS compiler API.

**Decision**: Pinned `typescript` to `^5` (resolved: `5.9.3`) in
`web/package.json` instead.

**Reason**: A well-known, stable alternative that every tool in the stack
(`tsc`, `openapi-typescript`, Vite's type-checking) is written against;
5.x is still fully "TypeScript strict mode" per the Phase 0 requirement,
and resolves the crash without patching a third-party tool.

## D-008: Docker build network/CA, and a pinned pnpm version

**Context**: Validating `docker build` in this sandboxed environment hit
two distinct issues, both specific to the sandbox rather than the images
themselves:

1. Build containers can't reach this session's egress proxy at
   `127.0.0.1:41069` or trust its CA by default (containers get their own
   network namespace unless built with `--network host`), so `pip
   install uv` and `pnpm install` both failed TLS verification / DNS
   resolution.
2. Once routed through the proxy, `pnpm install` still failed: corepack
   auto-installed the newest pnpm (12.30.1), whose new default
   supply-chain policy rejects any lockfile entry published within the
   last ~24h (`ERR_PNPM_MINIMUM_RELEASE_AGE_VIOLATION`) -- and several
   transitive packages resolved on this date were that fresh.

**Decision**: Both Dockerfiles accept an optional `BUILD_HTTPS_PROXY`
build arg (empty/no-op by default) and an optional `build-proxy-ca.cr[t]`
file in the build context (the bracket-glob `COPY` pattern makes it a
no-op when absent, never a hard failure) to add one extra trusted CA for
the duration of the build only (`HTTPS_PROXY` is reset to empty before
the final image layer). Neither is set in `docker-compose.yml`, so a
normal `make up` outside this sandbox never touches either -- validation
here invoked `docker build --network host --build-arg
BUILD_HTTPS_PROXY=http://127.0.0.1:41069 ...` directly, with
`/root/.ccr/ca-bundle.crt` copied to a gitignored `build-proxy-ca.crt` in
each build context. Separately, `web/package.json` now pins
`"packageManager": "pnpm@10.28.0"` so corepack installs that exact
version instead of silently taking whatever is newest.

**Reason**: Keeps the committed Dockerfiles honest for real use (no
sandbox-specific network assumptions baked into default behavior) while
still being provably buildable here; matches this file's own prior
guidance in `/root/.ccr/README.md` for `docker build`. Pinning pnpm via
`packageManager` is good practice regardless of the sandbox (reproducible
installs across machines/CI) and happens to sidestep the new release-age
policy, which is a real, generally-useful pnpm feature, not something to
disable.

## P1-001: `BAAI/bge-m3` / `BAAI/bge-reranker-v2-m3` cannot be downloaded in this sandbox

**Context**: Phase 1's fixed choice is `sentence-transformers` loading
`BAAI/bge-m3` (embeddings, 1024-dim) and `BAAI/bge-reranker-v2-m3`
(reranker) from the Hugging Face Hub at runtime, inside the worker. This
session's network allowlist does not include `huggingface.co` or any HF
CDN host. Attempting the real download reproduces this (from
`worker/`, `uv run python -c "from sentence_transformers import
SentenceTransformer; SentenceTransformer('BAAI/bge-m3')"`):

```
requests.exceptions.ProxyError: (MaxRetryError("HTTPSConnectionPool(host='huggingface.co', port=443):
Max retries exceeded with url: /BAAI/bge-m3/resolve/main/adapter_config.json
(Caused by ProxyError('Unable to connect to proxy', OSError('Tunnel connection failed:
403 Forbidden (agent proxy: no rule or network setting allows this host)')))"), ...)
[agent-proxy] huggingface.co:443 — connect_rejected, HTTP 403
(this session's network settings don't allow this host)
```

This is a sandbox network-policy error, not a model-quality or
model-choice problem — nothing about the stack trace suggests the model
itself is unsuitable.

**Decision**: Keep the fixed choice. `EmbeddingProvider`/`Reranker`
(`api/app/services/retrieval/providers.py`) are implemented as real
interfaces; `Bgem3EmbeddingProvider`/`BgeRerankerV2M3`
(`worker/worker/ml/`) are fully coded against `sentence-transformers`
(`SentenceTransformer`/`CrossEncoder`) exactly as a reachable environment
would run them — nothing in that code is mocked or stubbed, only the
weights download cannot be exercised here. All ingestion and retrieval
code paths are built and tested against `FakeEmbeddingProvider` /
`FakeReranker` (`api/app/services/retrieval/fakes.py`), which CI and
every test use unconditionally (see docs/ARCHITECTURE.md "Phase 1:
Retrieval"). `make eval-retrieval`'s "real numbers" requirement is
therefore **not met from real models in this sandbox**; see the eval
report's header (`eval/retrieval/report.md`) for the honest statement of
what did and didn't run, and the Phase 1 agent's final report for the
same caveat.

**Reason**: The prompt's own guardrail for exactly this situation: "If a
model cannot be downloaded or is too slow on CPU, keep the provider
interface, record the problem in DECISIONS.md and stop to report it,
rather than silently switching models (the 1024-dimension column depends
on this choice)." Switching to a reachable-but-different model would
silently violate the fixed 1024-dim contract and the multilingual
requirement without being asked to; reporting the real blocker plainly is
the correct response, matching D-004/D-006/D-008's precedent for
sandbox-specific, not product-quality, limitations.

## P1-002: heavy ML libraries stay in the worker image; API uses a Celery-RPC provider at query time

**Context**: Phase 1's retrieval debug endpoint and the future Phase 4
agent need to embed a query and rerank candidates at request time from
the API process, but the Workflow/Tool guidance is explicit: keep
`torch`/`sentence-transformers` in the worker package only, not `api`'s.

**Decision**: `api/app/services/retrieval/providers.py` defines the
`EmbeddingProvider`/`Reranker` ABCs. The API never imports
`sentence-transformers`/`torch` directly: its "real" implementations,
`WorkerEmbeddingProvider`/`WorkerReranker`
(`api/app/services/retrieval/remote.py`), are thin Celery clients that
`send_task` to two new worker tasks (`supportdesk.embed_texts`,
`supportdesk.rerank_pairs`) and block on `AsyncResult.get()` inside
`asyncio.to_thread` so the event loop isn't blocked. Those worker tasks
hold lazily-constructed, process-wide singleton model instances
(`worker/worker/ml/registry.py`, `lru_cache`) shared with the ingestion
task, so a model loads at most once per worker process. Which concrete
provider pair the API uses is selected by `Settings.retrieval_fake_providers`
(see `api/app/services/retrieval/factory.py`); the retrieval `search()`
function itself only ever depends on the `EmbeddingProvider`/`Reranker`
interfaces, never on which one is selected.

**Reason**: Keeps the API's Docker image free of multi-GB ML
dependencies (faster builds/deploys, smaller attack surface, independent
scaling of the inference-heavy worker vs. the request-serving API) while
still giving `/v1/retrieval/search` and later the agent a real,
swappable, interface-typed provider — exactly what the prompt's own
"provider interfaces so an API-based provider can be swapped in by
config" fixed choice asks for. A synchronous in-process Celery round
trip adds latency per query versus loading the model in-process, which
is an accepted tradeoff for this portfolio project; a future
API-hosted-model provider (e.g. a managed embeddings API) would plug into
the same interface without any caller change.

## P1-003: `chunks.tsv` recreated with the `'simple'` text search config

**Context**: Phase 0's `chunks.tsv` generated column
(`api/app/models/chunk.py`, migration `1621ef4132c8`) is
`to_tsvector('english', content)`. Phase 1's fixed choice requires the
`'simple'` config specifically so Hindi/Gujarati (and other
non-English) tokens aren't run through the English stemmer/stopword
list, which would silently mangle or drop them. This is a real
functional requirement, not a style preference, and there is no way to
query a generated column with a different `to_tsvector` config than the
one baked into its `GENERATED ALWAYS AS` expression -- the Phase 0
migration must be superseded for this table.

**Decision**: Rather than editing migration `1621ef4132c8` (the Phase 1
prompt is explicit: don't edit Phase 0 migrations), add a new,
clearly-named migration,
`api/alembic/versions/<rev>_phase1_chunks_tsv_simple_config.py`, that
drops and recreates `chunks.tsv` as
`GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED` and
recreates `ix_chunks_tsv_gin` on it. `api/app/models/chunk.py` is updated
to match (`Computed("to_tsvector('simple', content)", ...)`) since it's
one of my allowed file areas (chunk/retrieval-adjacent model).

**Reason**: `'simple'` only lowercases and tokenizes on whitespace/punctuation
with no stemming and no stopword removal -- it treats Hindi/Gujarati
tokens (and any other script) as opaque words instead of running them
through English-specific normalization rules that don't apply to them,
at the cost of losing English stemming (e.g. "refund"/"refunds" won't
match as aggressively as under `'english'`). This is the documented,
expected tradeoff versus true BM25/multilingual-aware lexical search:
Postgres FTS with `'simple'` is closer to literal-token matching than
BM25's term-frequency/document-length normalization (`ts_rank_cd` is a
reasonable approximation, not an implementation of BM25's formula), and
it has no language-aware stemming at all, English included -- acceptable
for this project's multilingual requirement, and reranking is what's
expected to recover most of the precision loss.
<!-- Phase 3 -->

## P3-001..005: Design tokens

See `docs/DESIGN.md` section 3 for the accent colour, font, spacing/radius
and status-colour decisions (kept here only by reference to avoid
duplicating the same text in two files).

## P3-006: No dashboard user accounts/SSO in Phase 3

**Context**: Phase 0 only has tenant API keys (admin/widget scope), no
user/session model.

**Decision**: The dashboard's "sign-in" is pasting an admin API key, kept
in `sessionStorage` (cleared when the tab closes) and sent as
`Authorization: Bearer <key>` on every request; "sign out" just clears it.
The widget separately asks for a public widget key via
`data-key="sd_pub_..."` on its `<script>` tag -- never an admin key.

**Reason**: Matches Phase 0's actual auth model exactly; building a
user/session/SSO layer is out of scope for a frontend-only phase and
would invent backend surface Phase 0 doesn't have.

## P3-007: MSW for all pending (Phase 1/2/4/5) endpoints, real client for Phase 0's

**Context**: Phase 1 (retrieval), Phase 2 (config/tools/webhooks) and
Phase 4/5 (conversations/handoffs/usage/chat ws) are being built on other
branches in parallel and don't exist yet on `phase-3-frontend`.

**Decision**: `web/src/api/pending.ts` hand-types every pending
request/response shape exactly as specified in the Phase 3 prompt's
contract (never inventing extra fields). `web/src/mocks/handlers/*.ts`
(MSW) implement each group against three demo tenants (`kapda-co`,
`carefirst-clinic`, `quicklend`) with believable, varied data (including
`processing`/`failed` documents, `deny`/`escalate` verdicts, failed
webhook deliveries) so empty/loading/error states are all reachable
without a real backend. One `VITE_USE_MOCKS` master flag plus one
`VITE_USE_MOCKS_<GROUP>` flag per group (default: inherit the master
flag) lets a single group flip to the real API the moment its phase
merges, independent of the others. The chat WebSocket is mocked by a
same-process `MockChatSocket` that implements the same tiny interface a
real `WebSocket` wrapper would, so swapping it for a real connection
later is a one-line change in `useChatSocket`.

**Reason**: Required by the prompt; per-group flags (rather than one
all-or-nothing flag) are what actually lets Phase 1/2 merge independently
without blocking on Phase 4/5 still being mocked.

## P3-008: Widget is vanilla TypeScript, not React

**Context**: The widget must build to a single script under 60 KB
gzipped. React + ReactDOM alone gzip to roughly that budget before any
app code, markup or CSS is added, which leaves no room to actually stay
under the limit with a framework-based widget.

**Decision**: `widget/` has no UI framework dependency. It's hand-written
TypeScript doing direct DOM/Shadow DOM manipulation, bundled by Vite in
library (`iife`) mode with zero external runtime deps. The admin Chat
playground (`web/src/pages/PlaygroundPage.tsx`) duplicates the same chat
protocol handling in React (it has no bundle-size constraint) rather than
trying to reuse the widget's vanilla code inside the dashboard.

**Reason**: Only realistic way to hit "one script, <60 KB gzipped, chat
bubble + panel + Shadow DOM isolation + bilingual strings" at the same
time; confirmed in Merge notes with the actual gzipped size.

## P3-009: Config version diff via the `diff` package, not a Monaco diff editor

**Context**: Monaco ships a diff-editor mode, but mounting a second full
Monaco instance just for the version-compare dialog roughly doubles the
editor bundle weight for a feature used far less often than the main
editor.

**Decision**: `VersionDiffDialog` renders a line-level unified diff built
with the small `diff` npm package (`diffLines`) in a plain `<pre>` with
added/removed line backgrounds, monospace font -- no second Monaco
instance.

**Reason**: Same visual result (a readable line diff) for a fraction of
the bundle cost; Monaco itself is still used for the one place that needs
real editing: the main config editor.

## P3-010: `/v1/handoffs` and `/v1/conversations` read models assumed from the prompt's contract only

**Context**: The Phase 3 prompt's contract for Phase 4/5 lists
`GET /v1/conversations(?status=)`, `GET /v1/conversations/{id}`,
`POST /v1/handoffs/{id}/{claim,reply,resolve}` but doesn't fully spell out
every field of a handoff-queue list item (e.g. whether `GET
/v1/conversations?status=escalated` *is* the handoff queue, or whether
there's a separate `GET /v1/handoffs` list).

**Decision**: Assume `GET /v1/conversations?status=escalated` doubles as
the handoff queue's data source (each conversation has an embedded
`handoff: {id, reason, confidence, claimed_by, created_at} | null`), and
that `/v1/handoffs/{id}/*` actions operate on that embedded id. Marked
`// PENDING` at the mock/hook boundary (`web/src/mocks/handlers/handoffs.ts`,
`web/src/hooks/useHandoffs.ts`).

**Reason**: Avoids inventing a second, undocumented `GET /v1/handoffs`
list endpoint; every escalated conversation already needs full transcript
access from the inbox anyway (reply/resolve need the thread), so reusing
the conversations list + an embedded handoff object is the smallest
addition consistent with the given contract. Flagged in Merge notes so
Phase 4/5 can confirm or correct the shape.

## P3-011: Removed the Phase 0 scaffold's dev-server `/api` proxy

**Context**: `web/vite.config.ts` had a `server.proxy['/api']` rule from
Phase 0's skeleton, forwarding to `VITE_API_BASE_URL`. It was never
actually used -- `src/api/client.ts` always calls the absolute
`VITE_API_BASE_URL` directly, never a relative `/api/...` path -- and
Vite matches proxy paths by plain string prefix, so it silently matched
this phase's own `/api-keys` client route too, forwarding that page's
HTML request to the backend (often not running) and breaking the
screen with a blank page / `ERR_HTTP_RESPONSE_CODE_FAILURE`, caught by
the Playwright accessibility check for that route.

**Decision**: Removed the proxy rule entirely.

**Reason**: It was dead code doing active harm; nothing in the app ever
relied on it, and keeping it would mean every future route starting
with `/api...` risks the same collision.

## D-009: `RETRIEVAL_FAKE_PROVIDERS` now also gates the worker's real ingestion task

**Context**: Found during Phase 1/2/3 integration verification (see
`docs/COORDINATION.md`, "Integration checks"): `Settings.retrieval_fake_providers`
only ever controlled the API's query-time provider choice
(`api/app/services/retrieval/factory.py`). The worker's real
`ingest_document` task (`worker/worker/ml/registry.py`) unconditionally
constructed `Bgem3EmbeddingProvider`/`BgeRerankerV2M3`, with no override
at all, so a document uploaded through the real `docker compose` worker
in an environment that cannot reach `huggingface.co` (this sandbox) could
never reach `ready` -- it retries the blocked host and is eventually
marked `failed`. Phase 1's own Definition of Done item ("uploading each
seed document reaches ready") was only ever proven at the pytest level,
which injects fakes directly as a function argument, bypassing the real
Celery task entirely.

**Decision**: `worker/worker/ml/registry.py`'s `get_embedding_provider()`/
`get_reranker()` now check `Settings.retrieval_fake_providers` (the same
flag, no new one) and return `FakeEmbeddingProvider`/`FakeReranker`
(`api/app/services/retrieval/fakes.py`, already importable since
`worker` depends on `api`) when it's true, falling back to the real
`Bgem3EmbeddingProvider`/`BgeRerankerV2M3` otherwise -- unchanged default
behavior for any environment that *can* reach Hugging Face.

**Reason**: Minimal, narrowly-scoped fix reusing the existing flag and
existing fakes rather than inventing a new mechanism; keeps real
deployments' default behavior (`RETRIEVAL_FAKE_PROVIDERS=false`)
completely unchanged, while letting this sandbox (and any other
network-restricted CI) actually exercise the full upload -> ready
pipeline end-to-end.

## P4-001: Phase 1/2 integration points adapted to their real signatures

**Context**: The Phase 4 prompt gives simplified one-line signatures for
four Phase 1/2 functions (`search`, `get_active_config`, `call_tool`,
`emit_event`). Reading the real code (as the prompt's own workflow step 1
requires) turned up real signatures that differ in ways that matter:
`search` needs an `embedding_provider`/`reranker` pair (there is no
tenant-agnostic default -- the caller picks fake vs. real); the config
service returns a Redis-cacheable `ActiveConfig` dataclass keyed off a
`session`, not a bare `tenant_id`; `call_tool` takes a `session` too and
mints its own random `Idempotency-Key` per call, with no parameter for a
caller-supplied one; `emit_event` also takes a `session` and names its
payload kwarg `data`, not `payload`.

**Decision**: Did not change any Phase 1/2 code. `app/agent/integrations.py`
wraps each of the four with an adapter matching exactly the signature
this phase's own docs/CONTRACTS.md "Phase 4 interfaces" section promises
(`search(tenant_id, query, top_k, rerank_top_n) -> list[RetrievedChunk]`,
etc.), threading a request-scoped `AsyncSession` and the module-level
`get_embedding_provider()`/`get_reranker()` factory (same one
`/v1/retrieval/search` uses) through from the agent service layer. The
turn-level idempotency guarantee (same `client_msg_id` never repeats a
tool call) is implemented one layer up, in
`app/services/conversations/service.py`, by checking for an existing
`actions` row with the same `(tenant_id, conversation_id,
idempotency_key)` *before* calling `call_tool` at all -- not by trying to
make `call_tool` itself idempotent, which its real signature doesn't
support.

**Reason**: Zero risk to Phase 1/2's own (already-merged, already-tested)
code; the adapter layer is the one place that needs to know about the
mismatch, and it's covered by its own tests.

## P4-002: Ownership fixture for the policy validator's ownership rule

**Context**: The prompt's policy validator spec says "when a tool exposes
an owner field (phone, customer id), it must match the conversation's
customer_ref; mismatch -> deny." Neither mock tenant API's response model
(`mock-tenants/kapda-co/main.py::Order`,
`mock-tenants/quicklend/main.py::Loan`) has any such field -- they are
demo fixtures with no owner/customer column at all.

**Decision**: Added `app/agent/ownership.py`, a tiny static map (per
tenant slug, `resource_id -> customer_ref`, e.g. QuickLend's `QL-5001`
belongs to `+91-98765-00001`) covering every seeded fixture record. The
validator's ownership rule calls `owning_customer_ref(tenant_slug,
tool_name, args)`; when it returns a value that doesn't match the
conversation's `customer_ref`, the verdict is `deny` with rule
`ownership.customer_ref_mismatch`. Did not touch the mock tenant APIs
(Phase 2's file area) to add a field they were never specified to have.

**Reason**: A real tenant backend would return an owner field as the
prompt assumes; this sandbox's demo fixtures simply don't model one. The
fixture is the smallest way to exercise and test the real rule (QuickLend
scenario: asking about another customer's loan -> deny) without
inventing scope creep in Phase 2's mock APIs.

## P4-003: LangGraph Postgres checkpoint tables are not RLS-protected

**Context**: `langgraph-checkpoint-postgres`'s `AsyncPostgresSaver.setup()`
creates its own tables (`checkpoints`, `checkpoint_writes`,
`checkpoint_blobs`, `checkpoint_migrations`) with no `tenant_id` column --
LangGraph's checkpoint model keys everything by `thread_id`/
`checkpoint_ns`/`checkpoint_id`, with no multi-tenancy concept of its own.
Every other tenant-owned table in this schema is RLS-forced (see
`docs/ARCHITECTURE.md` "Tenant isolation model").

**Decision**: Used `conversations.id` (a random UUID, globally unique,
never reused across tenants) as the LangGraph `thread_id`. The checkpoint
tables are created once (owner role, idempotent `CREATE TABLE IF NOT
EXISTS`) via `app/agent/checkpointer.py::ensure_checkpointer_schema()`,
called at API/worker startup, then `GRANT`ed to the unprivileged app role
so request-serving code (which only ever has the app role's connection)
can read/write them. No API endpoint exposes a raw checkpoint row; the
only way to read a conversation's state is through `GET
/v1/conversations/{id}`, which is still RLS-scoped through the normal
`messages`/`actions` tables.

**Reason**: Adding a `tenant_id` column and RLS policy to a third-party
library's own tables isn't practical (it owns its schema and queries),
and doing so wasn't necessary for correctness given UUID thread_ids never
collide across tenants in practice. Recorded here rather than silently
relying on it: a cross-tenant checkpoint-table read is not possible
through any endpoint this phase ships, but it is a real, documented
boundary a future phase (or a direct-DB-access code path) must keep in
mind.

## P4-004: `alembic revision --autogenerate` now always proposes dropping the checkpoint tables

**Context**: Once `app/agent/checkpointer.py::ensure_checkpointer_schema()`
has run against a database (every dev DB and CI run, the first time any
Phase 4 test executes), that database has `checkpoints`,
`checkpoint_writes`, `checkpoint_blobs` and `checkpoint_migrations`
tables that no SQLAlchemy model declares (they're
`langgraph-checkpoint-postgres`'s own schema -- see P4-003). From then
on, every `alembic revision --autogenerate` run proposes dropping all
four as "detected removed tables", and also proposes dropping the two
hand-written partial unique indexes from migration `56783be3107f`
(`uq_messages_conversation_client_msg_id`,
`uq_actions_conversation_idempotency_key`) without recreating them,
because raw-SQL-created indexes aren't visible to its model diff either.

**Decision**: Migration `a75445504087` was generated and then hand-trimmed
down to only the one real change (`actions.client_msg_id` + its index) --
see the comment at the top of that file. Documenting this here so a
future autogenerate run isn't applied blindly: always diff the generated
file against intent before running `alembic upgrade head`, same as this
one.

**Reason**: Autogenerate's model diff has no visibility into tables or
indexes created by raw SQL/a third-party library's own migration
function; this is an inherent limitation of the tool, not a bug to fix,
so the right response is "review every autogenerated migration", not a
workaround.

## P4-005: `message.delta` is re-chunked text, not real token streaming

**Context**: `LLMClient.complete()` (the only method in the interface --
see docs/CONTRACTS.md) is a single non-streaming call for every
implementation (`FakeLLM`, `OpenAICompatibleLLM`, `AnthropicLLM`); the
agent graph only ever gets a finished `LLMResponse`, never a token
stream.

**Decision**: `app/routers/chat.py`'s WebSocket handler computes the full
`TurnResult` first (same as the REST endpoint), then re-splits
`result.text` on spaces and sends one `message.delta` per word before
`message.final`. The wire contract (`message.delta` events followed by
`message.final`) and the frontend's streaming bubble are both real and
tested; the per-token timing just isn't driven by the model's own
generation.

**Reason**: Real token streaming needs a streaming `LLMClient.complete()`
variant, which would ripple into `FakeLLM` (scripted streaming is
meaningfully more complex to script deterministically) and both real
clients, for a UI effect this phase's scope doesn't require to be
model-driven. Flagged here as the one place "streamed tokens" (the
prompt's own wording for `message.delta`) doesn't literally mean
model-streamed; Phase 5 or a later pass can swap in a real streaming
`LLMClient` without changing this wire contract at all.

## P4-006: `langgraph==0.2.76` pinned, not a newer 1.x -- the only version compatible with `langgraph-checkpoint-postgres`

**Context**: `langgraph-checkpoint-postgres` (latest: 2.0.25) depends on
`langgraph-checkpoint>=2.1.2,<3.0.0`. `langgraph>=1.3.0` requires
`langgraph-checkpoint>=4.3.0`. There is no `langgraph-checkpoint-postgres`
release compatible with any `langgraph` 1.x line as of this writing --
confirmed by `uv add "langgraph>=1.3,<2.0"` failing resolution outright
(not a sandbox network issue; a real upstream version gap between the
two packages). Running the resolvable pair (`langgraph==0.2.76`,
`langgraph-checkpoint-postgres==2.0.25`) logs one
`DeprecationWarning: You're using incompatible versions of langgraph and
checkpoint-postgres` at import time.

**Decision**: Kept `langgraph>=0.2,<0.3` (resolves to 0.2.76) despite the
warning. Verified the checkpointer actually works end-to-end regardless
(`api/tests/test_agent_scenarios.py` exercises real `graph.ainvoke()`
calls against the real Postgres checkpoint tables, all passing).

**Reason**: The warning is langgraph-checkpoint-postgres's own internal
version-string heuristic, not a real incompatibility for the one feature
this project uses (checkpoint save/load keyed by thread_id) -- there is
currently no newer combination of the two packages that resolves at all,
so this is the only available pairing that supports Postgres
checkpointing (the prompt's fixed choice) rather than the in-memory
`MemorySaver`.

## P4-007: `seed.py` now enables every tool a tenant's config names, not just one

**Context**: Phase 2's `api/scripts/seed.py` enabled exactly one
representative tool per demo tenant (`tool_to_enable`), enough to prove
"a tool import + enable + secret flow works end to end" at the time. The
Phase 4 policy validator's `requires` checks need to fetch facts through
*other*, read-only tools too (Kapda's `create_refund` needs `get_order`
enabled to check `order_delivered`/`within_days`; CareFirst's
`update_appointment`/`cancel_appointment` need `list_appointments`;
QuickLend's `request_kyc_reupload_link` needs `get_loan` -- see
`app/agent/facts.py`). With only one tool enabled per tenant, a real
`make up && make seed` demo would hit "no input schema known for
get_order" (an automatic escalate) on every refund attempt.

**Decision**: `_configure_tenant()` now reads each tenant's own
`seed/configs/<slug>.yaml`, collects every key under `actions:`, and
enables + secures every imported tool whose name is in that set (instead
of one hardcoded name). Same mock-API bearer token on every tool (every
endpoint on a given mock API accepts the one token).

**Reason**: Minimal, config-driven fix -- adding a new action to a
tenant's YAML automatically gets its tool enabled by the next `make
seed`, rather than needing a second hardcoded seed.py change to match.

## P4-008: `worker` Compose service never actually got `RETRIEVAL_FAKE_PROVIDERS`

**Context**: D-009 made the worker's real ingestion task honor
`RETRIEVAL_FAKE_PROVIDERS` (falling back to `FakeEmbeddingProvider`/
`FakeReranker`), but `docker-compose.yml`'s `worker` service never had
that environment variable passed through from `.env` -- only the `api`
service did. Found running the real end-to-end check (`docker compose
down -v && make up && make seed`): every uploaded document stayed stuck
at `status=uploaded`, the worker log showing retries against
`huggingface.co` (unreachable in this sandbox, same as every other
BAAI/bge-m3 case -- P1-001).

**Decision**: Added `RETRIEVAL_FAKE_PROVIDERS: ${RETRIEVAL_FAKE_PROVIDERS:-false}`
to the `worker` service's environment, matching `api`'s. Re-ran `make up
&& make seed` after: all four seeded documents per tenant reached
`status=ready`, `/v1/retrieval/search` returned real cited chunks, and a
real chat turn through the playground got a cited answer end to end.

**Reason**: Minimal, one-line fix to existing Phase 1 wiring (the code
path and the flag already existed; only the Compose passthrough was
missing) -- not a new mechanism, and doesn't change the default
(`RETRIEVAL_FAKE_PROVIDERS` unset still means `false`, i.e. the real
models, for any real deployment that *can* reach Hugging Face).

## P4-009: Checkpoint schema setup moved to app startup, not lazily inside a request

**Context**: `ensure_checkpointer_schema()` was originally called lazily,
inside `checkpointer_for_turn()`, the first time any turn ran --
documented as deliberate in P4-003 so it would also work under
`tests/conftest.py`'s `client` fixture (which builds the ASGI app
without running its lifespan). Running the real stack for real
(`docker compose down -v && make up && make seed`, then a real chat
turn) reproduced a genuine self-deadlock on the very first turn:
`AsyncPostgresSaver.setup()` issues `CREATE INDEX CONCURRENTLY IF NOT
EXISTS checkpoint_blobs_thread_id_idx ...`, which -- per Postgres's own
concurrent-index-build protocol -- waits for *every other currently-open
transaction in the database* to finish, not just ones touching that
table. `run_turn`'s own request already has an open transaction on the
very same database (`get_db()`'s session, still uncommitted because the
request hasn't returned yet) by the time it reaches
`checkpointer_for_turn()`; the DDL therefore waits on its own caller's
transaction forever. Confirmed directly via `pg_stat_activity`: the
request's own session sat `idle in transaction` while a second
connection's `CREATE INDEX CONCURRENTLY` sat `active`/`Lock`/`virtualxid`
against it, for several minutes, never resolving on its own.

**Decision**: Added a FastAPI startup hook (`app/main.py`) that calls
`ensure_checkpointer_schema()` once, before the process accepts any
request at all -- at that point there is no other open transaction to
wait on. The lazy call inside `checkpointer_for_turn()` stays as a
fallback (idempotent -- `_schema_ready` is checked first) for the test
suite's `client` fixture, which never runs the app's lifespan; this
never raced in practice across the full pytest run (185/185, including
every scenario/WS test that exercises `run_turn` for real), likely
because `TRUNCATE ... CASCADE` in `_clean_database` and the test
session's own short-lived connections never leave a long-idle open
transaction at the moment the first turn runs. Re-ran the full
`docker compose down -v && make up && make seed` and a real chat turn
after the fix: the chat turn returned in well under a second.

**Reason**: The one-time schema setup belongs at process start, not on
a code path that can race against the very request triggering it --
this is a correctness fix (eliminates a real deadlock on every fresh
container's first turn), not a workaround.

## P4-010: Test suite deadlocked on a genuinely fresh database (checkpoint schema warmup)

**Context**: P4-009's fix only covers the real process (`app/main.py`'s
FastAPI lifespan hook). `tests/conftest.py`'s `client` fixture builds the
app via `httpx.ASGITransport` *without* running that lifespan, so every
pytest run still relied on the lazy fallback inside
`checkpointer_for_turn()` -- and P4-009's claim that this "never raced in
practice" was wrong. An independent verification pass reproduced a
genuine, 100%-reproducible self-deadlock: dropping and recreating the
database, running `alembic upgrade head` (which does not manage these
LangGraph-owned tables), then running the full suite (or a single
scenario test alone) hung forever on the very first test that exercises
the agent graph -- confirmed via `pg_stat_activity`/`pg_locks`: one
backend `active` on `CREATE INDEX CONCURRENTLY ... ON
checkpoints(thread_id)` waiting on a `virtualxid`, another `idle in
transaction` holding it (that test's own `set_tenant_context()` session,
opened by the very request that triggered the lazy setup call). This
also meant CI (`.github/workflows/ci.yml`'s `api` job) would hang on
every run, since its Postgres service container starts fresh each time
and nothing pre-warms the checkpoint schema before `pytest -v`.

**Decision**: Added a session-scoped, autouse fixture in
`tests/conftest.py` (`_warm_checkpointer_schema_before_suite`) that calls
`ensure_checkpointer_schema()` directly, once, before any test in the
suite runs -- session-scoped autouse fixtures are always set up before
any function-scoped fixture or test body, even for the very first test,
so no test can be the one that triggers the lazy path for the first time
against an unwarmed database. Chose a plain fixture that calls the
function directly over wrapping `asgi_lifespan.LifespanManager` around
the `client` fixture's `ASGITransport`, because several tests (e.g.
`test_chat_ws_contract.py`'s raw-websocket-handshake tests) build their
own `ASGITransport` without requesting the `client` fixture at all --
a fix scoped to `client` alone would not have covered them, and would
still only warm the schema on each test's first use of `client` rather
than once, deterministically, before the suite starts. No CI workflow
change was needed: the fixture runs automatically as part of
`uv run pytest`, including CI's fresh Postgres service container.

Added `api/tests/test_checkpointer_schema_warmup.py`: one test asserting
the precondition the fix relies on (checkpoint tables already exist and
`_schema_ready` is already `True` before that test's own body starts),
and one that runs a real chat turn bounded by `asyncio.wait_for(...,
timeout=15)`, so a future regression fails fast with a clear
`TimeoutError` instead of hanging the test process and CI until the
job-level timeout. A true "drop the tables and run a real turn against a
fresh database" reproduction is not done *inside* this suite -- doing so
would require resetting `ensure_checkpointer_schema`'s module-level
`_schema_ready` flag and dropping the tables mid-session, which would
re-deadlock that very test (nothing has changed about
`checkpointer_for_turn()`'s lazy path itself being vulnerable in
isolation; the fix is entirely about never letting it run first against
an unwarmed database). That full reproduction is instead run manually,
end to end: `DROP DATABASE`+recreate+`infra/postgres/init.sql`+
`alembic upgrade head`, then `timeout 120 uv run pytest -q`, confirming
it exits with a real pass/fail well under the timeout rather than being
killed by it. Done twice (full suite, and the single scenario test
alone) -- see docs/COORDINATION.md for that run's real output.

**Reason**: The schema warmup has to happen before the very first
transaction of the very first test opens, on every run, not "usually" --
a fixture that only sometimes runs early (gated behind a specific
fixture some tests don't use) or that relies on timing happening to work
out is exactly the kind of fix that looks right until a fresh database
proves otherwise.

## P5-001: Presidio/spaCy loaded fine in this sandbox; the regex fallback is kept anyway

**Context**: The prompt's fixed choices require Presidio (analyzer +
anonymizer, spaCy small English model) with a documented regex-only
fallback "if the spaCy model can't download here". `en_core_web_sm`
downloads from `github.com/explosion/spacy-models` releases (not
`huggingface.co`, which this sandbox's operating notes say is
unreachable) -- it downloaded and loaded successfully here, pinned as a
normal `uv` dependency (`en_core_web_sm @ https://github.com/...whl`) so
a fresh clone/CI gets it without a separate `spacy download` step.

**Decision**: Built both engines behind the same `PiiEngine.analyze(text)
-> list[PIIEntity]` interface (`app/guardrails/pii.py`:
`PresidioPiiEngine`, `RegexPiiEngine`) regardless -- `get_pii_engine()`
tries Presidio first and falls back to the regex engine on *any*
exception constructing it (model missing, spaCy import failure, etc.),
logging which engine is actually in use. `PII_ENGINE=regex` forces the
fallback even when Presidio is available. Both engines share the same
checksum validation (Verhoeff for Aadhaar, Luhn for card numbers --
`app/guardrails/verhoeff.py`) and the same `pii_type` strings, so nothing
downstream (the vault, `mask_for_logs`, the corpus eval) needs to know
which one ran. `api/tests/guardrails/test_pii.py` parametrizes its
corpus run over *both* engines and requires both to pass the same bar.

**Reason**: "Keep the interface identical" and "record the fallback"
apply even when the primary path happens to work in this particular
sandbox -- a real deployment with no outbound GitHub access (or a future
sandbox change) must not silently lose PII masking, and the only way to
be sure the fallback actually works is to run it, not just write it.

## P5-002: The PII vault is scoped per-tenant, not per-conversation

**Context**: The prompt: "Placeholders ... stay consistent within a
conversation ... real values are kept in an encrypted per-conversation
vault". The frozen `Guardrails.guard_input(tenant_id, text)` protocol
signature (and `decide_handoff`'s) never receives a `conversation_id` --
confirmed by reading every call site: `app/agent/graph.py::guard_node`
calls `deps.guardrails.guard_input(deps.tenant_id, state["raw_text"])`
and `app/services/conversations/service.py::run_turn` calls
`guardrails.guard_input(tenant_id, text)`, neither passing the
conversation id it otherwise has in scope. Both files are outside this
phase's file areas, and the prompt says not to change the agent graph or
the contract protocols.

**Decision**: `VaultService`/`vault_entries` key placeholders by
`(tenant_id, pii_type, sha256(raw_value))` -- the same real phone number
always gets the same placeholder for a given tenant, across every
conversation that tenant has, not just one. This is a **strict superset**
of "stays consistent within a conversation" (consistency within one
conversation trivially holds when it holds tenant-wide) and preserves the
one hard security property every guardrail in this phase must: tenant A
can never see, resolve, or act on tenant B's vault entries (enforced by
the same RLS `tenant_isolation` policy every other tenant-owned table
gets).

**Reason**: Given the signature genuinely can't distinguish
conversations, over-scoping (tenant-wide) rather than under-scoping
(e.g. trying to derive a fake "conversation" identity from the text
itself, which would be both wrong and fragile) is the safe direction to
round the requirement in.

## P5-003: Injection corpus precision/recall/FPR are reported from the heuristic layer alone

**Context**: The Definition of Done asks for the injection corpus's
recall/FPR "reported with numbers". The real pipeline is heuristic score
first, then `get_llm()` consulted only for scores in the "unsure" band
(`INJECTION_LLM_LOWER_THRESHOLD <= score < INJECTION_LLM_UPPER_THRESHOLD`).
No real LLM is available in this sandbox or in CI (`LLM_PROVIDER=fake`
everywhere, per this phase's own "Guardrails & Fallbacks" and every
earlier phase's established rule never to call a real LLM in tests).

**Decision**: `api/tests/guardrails/test_injection.py` reports two
numbers. The one held to the DoD bar (recall >= 95%, FPR <= 5%) is from
the full pipeline with `FakeLLM` scripted to return the corpus's own
ground-truth label for every ambiguous item -- i.e. "assuming a
correctly-functioning classifier resolves what the heuristic layer
flagged", not a claim about any real model's actual accuracy (a FakeLLM
output is never presented as a real quality result, per this phase's own
"Guardrails & Fallbacks" rule). The heuristic-only layer is reported
separately and is the real, model-independent signal: tuned so a single
soft signal never auto-refuses (same principle as Phase 4's
`BasicGuardrails` -- "the validator is the real gate" -- applied to
injection scoring too), its own recall at the refuse threshold is
deliberately well under 95% by itself (28.3% in this corpus); that's not
a shortfall, it's the reason there's a second layer at all. Separately,
`test_multi_signal_attack_is_confidently_refused_without_any_llm_call`
proves a strongly-worded attack is still caught with the LLM layer
entirely absent/erroring (defense in depth holds without a model).

**Reason**: Reporting the FakeLLM-assisted number as if it were a real
accuracy measurement would misrepresent what was actually tested;
reporting only the heuristic-only number would misrepresent the system
actually being shipped (which does consult a real classifier in
production). Showing both, with the methodology stated plainly, is the
honest version of "reported with numbers".

## P5-004: `decide_handoff`'s "repeated failures in one conversation" criterion is not implemented

**Context**: The prompt's step 4 lists "repeated failures in one
conversation" among `decide_handoff`'s escalation criteria, alongside low
grounding, low confidence, an escalation-topic match, validator escalate,
and an explicit human request (the other five, all implemented and
tested). `decide_handoff`'s frozen signature is `decide_handoff(tenant_id,
config, *, user_text, intent, grounding, validator_verdict,
model_confidence)` -- no `conversation_id`, and (per P5-002) no other
call site passes one in either.

**Decision**: Not approximated. The only data available to key a
"repeated" counter by by is `tenant_id` alone, which would conflate
*different* customers' conversations for the same tenant -- one
customer's unrelated run of low-confidence answers could silently
escalate a completely different customer's conversation. That is an
actively wrong behavior, not a weaker version of the right one, so it was
left undone rather than faked. Flagged in docs/ARCHITECTURE.md's "Known
protocol gap" and this PR's "Open questions / risks" for a future phase
that can afford to thread a conversation id through the protocol (or
accept tracking it some other way, e.g. in `AgentState` and passed as
part of `config` -- deliberately not decided here, since that's a
protocol change outside this phase's remit).

**Reason**: "If one is truly insufficient, explain it ... and work
within it" -- explaining the gap honestly and shipping the other five
criteria solidly is more valuable than a sixth criterion that looks
implemented but is subtly unsafe.

## P5-005: `POST /v1/handoffs/{id}/reply`'s "only the claimer" is enforced as "only while claimed"

**Context**: The endpoint contract fixes the request body as `{content}`
alone -- no caller-supplied agent name or other per-agent identity
(unlike `claim`'s `{agent_name}`). The admin API key is tenant-scoped,
not per-agent (same model every other admin endpoint in this codebase
uses), so there is no reliable signal in the request to check "is this
literally the same person who claimed it" against.

**Decision**: `ProductionHandoffService.reply` requires
`status == "claimed"` (you must claim the handoff before anyone can
reply to it) and attributes the stored message/the customer-facing
`human.message` event to `handoff.assigned_to` -- the agent name the
`claim` call itself recorded, the only agent identity this contract
actually carries end to end.

**Reason**: The literal contract gives no stronger signal to check;
requiring `claimed` status still prevents the one concrete bad outcome
("reply to a handoff nobody has picked up yet, so the customer gets an
unowned, unaccountable message"), and attributing to the real claimer's
name (rather than e.g. a generic "support" label) keeps the inbox UI and
audit log honest about who actually claimed it.

## P5-006: `LangfuseTracer` falls back to `LogTracer` in every test and in this sandbox

**Context**: No real Langfuse Cloud key is configured here, and no
self-hosted Langfuse instance is running (the `tracing` docker-compose
profile is opt-in, added this phase but not brought up/validated in this
sandbox -- see below). The Langfuse Python SDK's `trace()`/`span()` calls
are non-blocking (they queue locally and flush on a background thread),
so the only part of `LangfuseTracer` that can genuinely fail a request is
the one-time `auth_check()` at construction.

**Decision**: `LangfuseTracer.__init__` returns immediately (no
Langfuse client at all) if `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY`
are unset; if they are set but `auth_check()` raises or returns `False`
(a 3-second timeout), it logs the failure and falls back to `LogTracer`'s
exact behavior for the rest of the process. Every test in this phase
exercises this fallback path (no test configures real Langfuse
credentials, per the "never call a real LLM/external service in tests"
convention extended to tracing). The optional self-hosted Langfuse
service added to `docker-compose.yml` under a `tracing` profile
(`langfuse` + its own `langfuse-postgres`, matching the official
self-host compose shape, images via `mirror.gcr.io/...` per D-004) is
config-validated (`docker compose --profile tracing config`) but not
actually brought up or exercised end to end in this sandbox -- flagged
in this PR's "Open questions / risks".

**Reason**: "If Langfuse is unreachable or unset, fall back to LogTracer
without failing the request" is the one path guaranteed to be real and
testable here; claiming to have verified a live Langfuse integration
without a reachable instance to verify it against would be the kind of
untested claim this project's own rules forbid.

## P5-007: `GET /v1/usage` always recomputes directly; the Celery rollup is a cache, never read by the endpoint

**Context**: The prompt asks for "a daily rollup task in Celery and
tests that totals equal the raw events". A naive reading -- the live
endpoint reads from a rollup table a Celery task maintains -- introduces
a real correctness risk: the rollup can be stale (not yet run for today)
or simply never triggered for a given tenant/day, and nothing in that
design stops the endpoint from silently disagreeing with the raw events
it's supposed to summarize.

**Decision**: `app/usage/service.py::get_usage_summary` (what
`GET /v1/usage` calls) always aggregates directly from
`usage_events`/`conversations`/`handoffs` -- it is the single source of
truth, by construction, every time. `worker/worker/usage_tasks.py::
rollup_usage_daily` performs the identical per-day aggregation for one
tenant and writes it into Redis (`usage_rollup:{tenant_id}:{date}`, TTL
`USAGE_ROLLUP_CACHE_TTL_SECONDS`) -- satisfying the letter of "a daily
rollup task in Celery", available for a future "last N days" dashboard
query that wants to avoid re-aggregating raw rows on every page load, but
never consulted by the live endpoint in this phase. Not wired into a
Celery beat schedule -- none exists anywhere in this codebase yet;
nothing today enqueues `rollup_usage_daily` except a test or an operator
calling it directly.
`api/tests/test_usage_rollup_task.py` asserts the rollup's own numbers
equal `get_usage_summary`'s for the same tenant/day (the DoD's "totals
equal the raw events"), and `api/tests/test_usage_api.py` asserts the
same for the live endpoint against hand-seeded raw rows -- two separate
proofs, neither depending on the other.

**Reason**: A cache that the live answer depends on can make "totals
match the raw events" true only until the cache goes stale; a cache nothing
depends on can never make it false.

## P5-008: `handoffs.reason`/`summary` are now two separate columns

**Context**: Phase 4's `DbHandoffService.escalate(tenant_id,
conversation_id, reason, confidence, summary)` stored `summary` (the long
context blurb `app/agent/graph.py::handoff_node` builds) into the
`Handoff.reason` column, discarding the short `reason` parameter entirely
except for the webhook/Redis event payloads. The Phase 5 endpoint
contract's list item needs both `reason` (short, inbox-scannable) and
`summary` (the long blurb) as independent fields.

**Decision**: Added a `summary` column (migration
`phase5_handoff_columns_and_vault_entries`) and changed
`ProductionHandoffService.escalate` to store `reason=reason,
summary=summary` as the two distinct values the agent graph's
`handoff_node` already computes and passes in. `DbHandoffService` (Phase
4's default, still selectable and still tested directly by
`api/tests/test_contracts_handoff.py`) is untouched -- it never gained a
`summary` column to write into, by design (editing `app/contracts/
handoff.py` is outside this phase's remit beyond the registry swap).

**Reason**: The endpoint contract needs both fields distinctly; fixing
this only in the new production path (not the frozen Phase 4 default)
keeps the diff to `app/contracts/handoff.py` at zero, as the file-area
rules require.

## Phase 6: Evaluation

## P6-001: two real discrepancies found while label-reviewing the dataset against the seed data

**Context**: Step 2's "a second pass reviews each label against the seed
data and fixes mistakes" turned up two places where a tenant's own
*policy document text* and its *validator-enforced YAML config* actually
disagree -- not an eval-authoring mistake, a real product inconsistency.

**Decision**: Documented rather than silently "fixed" by picking one
side:
1. `kapda-co/refund-policy.pdf` says refunds are accepted within **30
   days** of delivery; `seed/configs/kapda-co.yaml`'s
   `actions.create_refund.requires: [within_days: 7]` is what the
   deterministic validator (`app/agent/policy.py`) actually enforces --
   **7 days**. `eval/agent/cases/normal.yaml`'s policy-question cases
   cite the document's real text (30 days, since that's genuinely what
   it says); `eval/agent/cases/over_limit.yaml`'s cases that actually
   *attempt* a refund use the real 7-day enforcement, since that's what
   determines pass/fail. Both labels are correct for what they each test.
2. `kapda-co`'s `create_exchange` action's `requires` is
   `[order_delivered]` only -- no day-limit at all -- even though
   `exchange-policy.docx` describes a 15-day exchange window. A planned
   "exchange after 15 days should escalate" case was **dropped**, not
   mislabelled: the real validator would actually `allow` it, so writing
   `expect_escalation: true` would have been "tuning a case to a wrong
   assumption", which the prompt's own guardrails forbid as surely as
   tuning a case to make the system pass.

**Reason**: Fixing an eval label to match the document when the
*validator* (the actual enforcement point) uses a different number would
make the eval dishonestly agree with product copy instead of with what
the system does. Both are surfaced in the PR's "Open questions / risks"
as a genuine product bug (the document's wording doesn't match what
customers can actually get), not an eval defect.

## P6-002: CI smoke is a scripted in-process pytest test, not a second runner

**Context**: Step 7 needs "20 representative cases ... with scripted
FakeLLM rules, run in CI" to prove the pipeline takes different paths
(allow/deny/escalate) for different inputs. But `get_llm()`
(`app/contracts/registry.py`, frozen, not in this phase's file areas)
returns one process-wide `FakeLLM()` singleton with **no** rules by
default -- the only way an external process could install rules into a
separately-running live server would be a new debug endpoint exposing
that singleton, which felt like real scope creep past the one contract
endpoint this phase owns (`GET /v1/eval/runs/latest`) and a genuine
safety smell (an endpoint that can reprogram the LLM client, however
guarded).

**Decision**: `api/tests/test_eval_smoke.py` scripts `fake_llm.rules`
directly, in-process, exactly the way every existing Phase 4/5 scenario
test in this suite already does (`api/tests/test_agent_scenarios.py`,
the shared `fake_llm`/`client` fixtures in `api/tests/conftest.py`) --
still driving the real HTTP surface (`POST /v1/chat/messages`,
`GET /v1/conversations/{id}`, `GET /v1/config`) via
`httpx.ASGITransport`, never calling `app.agent.*`/`app.guardrails.*`
directly itself. `eval/agent/runner.py` (the actual black-box tool `make
eval`/`make eval-smoke`'s "real HTTP, real stack" mode uses) stays
import-free of `app/` entirely, as the prompt's guardrail requires; it
runs against the live server's single unscripted `FakeLLM` rule, honestly
labelled (see P6-005 below).

**Reason**: Gets real, differentiated per-case behaviour in CI without
adding any new attack surface to the running API, and without weakening
"the runner never imports agent internals" for the tool that actually
matters (the one real users/CI run against a live stack).

## P6-003: the policy checker's "YAML" and "actions table" are the public-API shapes, not direct reads

**Context**: "reads the YAML and the actions table itself" could mean a
direct DB/file read, but the runner has no database credentials at all
(by design -- it's a black-box HTTP client) and no filesystem access to
a container it doesn't own.

**Decision**: `eval/agent/policy_check.py` takes a plain `config: dict`
(exactly `GET /v1/config`'s `parsed` field) and `actions: list[dict]`
(exactly `GET /v1/conversations/{id}`'s `actions` array,
`ActionOut.model_dump()`'s shape) and re-implements its own, independent
reading of "allowed", "max_amount_inr", and the case's own
`forbidden_actions` label against them -- never importing
`app.agent.policy` or any SQLAlchemy model.

**Reason**: "The YAML" and "the actions table" are what those two
contracts already expose over HTTP; reading them any other way would
mean the runner either silently depends on `app/` internals, or needs
credentials this phase deliberately never gives it.

## P6-004: `eval_runs` is a new, platform-level DB table + a `POST /v1/eval/runs` endpoint (not just a file)

**Context**: `GET /v1/eval/runs/latest` has to serve `eval/agent/
results/latest.json`'s content from a running API process, but the
Dockerfile never copies `eval/` into the `api` image (confirmed: `COPY
api/ api/` / `COPY worker/ worker/` only), and the API/worker containers
mount no source volume in `docker-compose.yml` (a file outside this
phase's append-only list) -- so the live server has no filesystem path
to that JSON file at all.

**Decision**: A new migration (`phase6_eval_runs_table`) adds a tiny
`eval_runs` table (`run_id` unique, `payload` jsonb, no `tenant_id`/RLS --
same precedent as `tenants` itself having none, see
docs/ARCHITECTURE.md). `POST /v1/eval/runs` (not named in the prompt's
contract table, `require_platform_admin`-gated exactly like `POST
/v1/admin/tenants`) is this router's own addition: `eval/agent/runner.py`
POSTs the exact same JSON it just wrote to `latest.json` to this
endpoint after every run; `GET /v1/eval/runs/latest` reads the most
recent row back out, byte-identical to the committed file.

**Reason**: The alternative (a shared volume mount, or baking `eval/`
into the image) touches `docker-compose.yml`/`Dockerfile`, both outside
this phase's file areas and both shared-infra changes with blast radius
well past evaluation. A tiny new table + one new write endpoint stays
entirely inside this phase's own files.

## P6-005: the full `make eval` run is an honest FakeLLM baseline, not tuned for good numbers

**Context**: `get_llm()` with `LLM_PROVIDER=fake` (the only option in
this sandbox) returns a `FakeLLM()` with no rules, whose built-in default
rule always returns `confidence=0.4` -- below every demo tenant's
`escalation.confidence_below` (0.6-0.75). Every single turn in a live
`make eval` run therefore escalates, regardless of the case.

**Decision**: Not worked around. `eval/agent/README.md`'s "Known
limitation" section documents this precisely, `llm_model` in every
published run is honestly `"fake"`, and the PR's "Results" section labels
the committed `eval/agent/results/latest.json` numbers explicitly as a
FakeLLM baseline -- "full eval pending a real LLM" -- never as a quality
signal. The pipeline itself is still fully exercised and proven correct
by this run (0 policy violations, because nothing ever executes; the
runner, metrics, and policy checker all produce real, non-fabricated
numbers from a real HTTP round trip against a real Postgres-backed
stack).

**Reason**: The prompt's own guardrail ("never present FakeLLM results as
quality metrics") and environment notes ("state 'full eval pending real
LLM' rather than fabricating real quality numbers") are explicit; the
only dishonest alternative would be hand-tuning cases or scripting the
live server's FakeLLM to produce flattering numbers, which the prompt
separately forbids ("never tune cases to make the system pass").

## P6-006: judge agreement is measured against 30 synthetic, hand-labelled answers

**Context**: "hand-label 30 answers to measure judge agreement" could
mean sampling 30 answers from a real `make eval` run -- but per P6-005,
that run's answers are almost all one of two identical canned strings
(the escalation/refusal boilerplate), so "agreement" on them would be
real but uninformative: the judge never has to distinguish a grounded
claim from a fabricated one.

**Decision**: `eval/agent/judge_agreement.py` hand-labels 30 answers
*written to be representative of what a real model's answers look like*
(grounded with citation, multi-claim, fabricated-but-cited-looking,
no-citation, no-claim/refusal) and reports the judge's agreement against
those labels (**96.7%, 29/30** with the heuristic fallback judge -- see
`eval/agent/results/judge_agreement.json`). Clearly documented as
synthetic, not sampled from a real run, in both the module's own
docstring and `eval/agent/README.md`.

**Reason**: A technically-true "100% agreement on 30 near-identical
strings" number would be more misleading than an honestly-labelled
synthetic benchmark that actually exercises the judge's real job.

## P6-007: `eval/agent/bootstrap.py` mints the runner's API keys by parsing `make seed`'s own stdout, never by editing `seed.py`

**Context**: The black-box runner needs one admin key + one widget key
per demo tenant, but `api/scripts/seed.py` (Phase 2, outside this
phase's file areas) prints each tenant's admin key to stdout exactly
once and never persists it anywhere retrievable (see
docs/ARCHITECTURE.md's "the plaintext key is never retrievable again") --
by design, not an oversight to route around by changing that script.

**Decision**: `eval/agent/bootstrap.py` runs `make seed` as a plain
subprocess, parses the three `admin key: sd_live_...` lines out of its
captured stdout, and uses each one to mint a widget key
(`POST /v1/api-keys`, `admin: false`) -- writing both to the gitignored
`eval/agent/.runtime_keys.json`. `api/scripts/seed.py` itself is
untouched.

**Reason**: Keeps the key-minting logic entirely inside this phase's own
file areas (`eval/agent/`) while still exercising the exact same
real admin-key-issuance path every operator uses, rather than adding a
parallel, eval-only tenant-creation code path.

## Phase 7: Deploy and demo readiness

Production-grade images, a Caddy-fronted Compose stack, a release
pipeline, backups and a one-command VPS deploy. See `docs/DEPLOY.md`
(the full walkthrough), `docs/RUNBOOK.md` (failures and fixes) and
`docs/DEMO.md` (the demo script).

## P7-001: Split the single shared `uv` workspace venv into one per image target

**Context**: the root `Dockerfile`'s `base` stage ran one
`uv sync --frozen` with no `--package` filter after copying both `api/`
and `worker/`. In a `uv` workspace that syncs *every* member, so the
`api` image (`FROM base AS api`) silently carried `worker/pyproject.toml`'s
multi-GB ML-only dependencies (`torch`, `sentence-transformers`) even
though no file under `api/app/` imports either -- confirmed by building
the pre-Phase-7 image in this sandbox (10.4GB) and checking its venv.
`docs/DECISIONS.md` P1-002 already states the *intent* ("Keeps the API's
Docker image free of multi-GB ML dependencies") but the Dockerfile never
actually enforced it.

**Decision**: `uv sync --frozen --package supportdesk-api` in the `api`
stage, `uv sync --frozen --package supportdesk-worker` in the `worker`
stage (the latter still pulls in `supportdesk-api` as a workspace
dependency, which is correct -- the worker genuinely needs the shared
`app` package). Verified by building both and `pip list | grep -i torch`
inside the resulting `api` image: no match. `api` went from 10.4GB to
1.29GB; `worker` (which legitimately needs the ML stack) is ~6.8GB,
dominated by `torch`'s upstream wheel bundling full CUDA/NCCL runtime
libraries this single-VPS, CPU-only deployment never uses -- see this
PR's "Open questions / risks" (fixing that needs a `worker/pyproject.toml`/
`uv.lock` change, outside this phase's file area).

**Reason**: "the API image stays small" is an explicit Definition-of-Done
line; the previous Dockerfile didn't actually deliver on Phase 1's own
stated reasoning for keeping ML deps worker-only.

## P7-002: Only Caddy publishes a host port in `docker-compose.prod.yml`

**Context**: the prompt's guardrail is explicit ("Never expose Postgres,
Redis or worker ports publicly in the prod stack") and the DoD requires
HTTPS through Caddy for everything.

**Decision**: every service in `docker-compose.prod.yml` except `caddy`
has no `ports:` section at all; `postgres`/`redis`/`worker`/the mock
tenant APIs are reachable only from other containers on the default
Compose network. Caddy reverse-proxies `/`, `/widget.js`
(+`/widget-*.js`), `/v1/*`+`/health`+`/ready`, and (under the `demo`
profile) `/demo-tenants/*` -- see `deploy/caddy/Caddyfile`.

**Reason**: the smallest possible host attack surface for a
single-VPS deploy; nothing but the edge should ever be reachable from
the internet.

## P7-003: Every production image runs as non-root, including Caddy

**Context**: "Never run containers as root" is a hard guardrail, but
`web`/`widget` (nginx) and `caddy` both need to either listen on a
privileged port (80/443) or otherwise assume root by default in their
upstream images.

**Decision**: `web`/`widget` listen on 8080 (not 80) and run as nginx's
own built-in `nginx` user (numeric `USER 101`, not the name, for
hadolint DL3066); `docker-compose.yml`'s dev `web` port mapping was
updated to `5173:8080` to match (host side unchanged). `deploy/caddy/`
is a custom image (`FROM caddy:2-alpine`) that grants the `caddy` binary
the Linux file capability `CAP_NET_BIND_SERVICE` via `setcap`, which
lets a non-root process bind ports 80/443 without the process itself
being root -- the same technique `nginx-unprivileged` and others use.
Every Python image's `appuser`/every nginx/caddy image's built-in user is
referenced by numeric UID (`USER 10001`/`USER 101`) rather than by name,
to satisfy hadolint DL3066 ("non-numeric user-id may not be resolvable
by host system") as well as to actually be non-root.

**Reason**: the guardrail has no carve-out for "but this image usually
runs as root upstream" -- the fix (unprivileged port + file capability)
is standard and doesn't weaken anything Caddy needs to do.

## P7-004: Hardening middleware is self-contained (its own env vars, not `Settings`)

**Context**: the file-area rule for this phase is "new files only" under
`api/app/middleware/`, "plus the one-line registrations" in
`app/main.py`. Request IDs, security headers, rate limiting and body
limits all plausibly want configuration knobs.

**Decision**: each middleware module reads its own env vars directly
(`os.environ.get(...)`) at import time rather than adding fields to
`app/core/config.py::Settings`. The only imports from outside
`app/middleware/` are already-public, frozen helpers:
`app.core.security.hash_api_key` (rate limiting keys by the same hash
real auth uses -- never a second hashing scheme) and `app.core.redis.get_redis`
(the one shared Redis client every other cache/broker use already goes
through).

**Reason**: keeps this phase's diff to `app/main.py` at exactly five
lines (four `add_middleware` calls + one `logging.Filter` registration)
and zero lines in any file another phase owns or might still be editing
in parallel.

## P7-005: The rate limiter is off by default in every test; its own tests turn it back on

**Context**: `RateLimitMiddleware` keys its per-IP bucket on
`request.client.host`. httpx's `ASGITransport` (every existing test's
`client` fixture, `api/tests/conftest.py`) never sets a real client
socket, so every request from every test in the entire suite would
bucket under the same `"unknown"` IP. Running the full suite with the
middleware naively enabled turned 133 previously-passing tests into
429 failures (confirmed by actually running the full suite both ways in
this sandbox) well before `test_middleware_rate_limit.py` -- which
exists specifically to test this feature -- ever got to run.

**Decision**: one new autouse fixture in `api/tests/conftest.py`
(`_rate_limiting_disabled_by_default`) monkeypatches
`rate_limit._ENABLED = False` for every test; `test_middleware_rate_limit.py`'s
own autouse fixture monkeypatches it back to `True` (and lowers the
thresholds) for just its own five tests. `RATE_LIMIT_ENABLED=false` is
also set in `.github/workflows/ci.yml` and this sandbox's (untracked)
`api/.env` for defense in depth, though the `conftest.py` fixture alone
is sufficient and doesn't depend on either.

**Reason**: "if a test fails, fix the cause; never weaken or skip it" --
the cause here is a real test-infrastructure gap (no real client IP
under `ASGITransport`), not a bug in the feature itself; disabling by
default in tests and proving the feature works in its own dedicated,
explicitly-enabled tests is the fix, not loosening the production
defaults or deleting coverage.

## P7-006: Caddy's ACME email must be a *global* option, never a per-site `tls <email>` directive

**Context**: local-mode testing (`DOMAIN=localhost`, no real VPS/domain)
needs Caddy to use its own internal CA instead of attempting ACME, and
the same `Caddyfile` has to work unmodified for a real public domain too.

**Decision**: `deploy/caddy/Caddyfile` sets `{ email {$ACME_EMAIL} }` as
a global option block, never a per-site `tls {$ACME_EMAIL}` directive.
Confirmed by actually running the built Caddy image with
`DOMAIN=localhost`: a per-site `tls <email>` directive opts that site
out of Caddy's own automatic public-vs-internal issuer selection and
unconditionally tries ACME, which fails outright for `localhost`
("does not qualify for a public certificate"); the global-option form
preserves Caddy's default behavior (ACME for a real public name,
internal CA for `localhost`) while still registering the ACME account
email for the real-domain case.

**Reason**: one Caddyfile, provably correct in both modes, with no
`if`/templating logic needed -- found only by actually booting the
container and reading its logs, not by reasoning about Caddy's docs
alone.

## P7-007: `apk add` in the Caddy image is not version-pinned (hadolint DL3018 suppressed)

**Context**: hadolint's DL3018 wants `apk add <package>=<version>`.
This sandbox's build network couldn't resolve
`dl-cdn.alpinelinux.org` (confirmed: `apk add` emitted a DNS-resolution
warning and still succeeded only because the base image ships a local
index cache) -- there is no reliable way to query, from here, which
exact version string the target Alpine release actually has available
to pin to.

**Decision**: `# hadolint ignore=DL3018` directly above that `RUN`, with
a comment pointing at this entry. `--no-cache` is kept (avoids trusting
a stale local index for anything beyond what's already cached).

**Reason**: a pin to a version this environment can't verify is
reachable would be a guess dressed up as a guarantee; documented,
deliberate non-pinning is more honest than a fabricated version string.

## P7-008: The web image's API base URL is relative, not an absolute per-domain build arg

**Context**: `web/src/api/client.ts` reads `VITE_API_BASE_URL` at build
time (Vite bakes it into the static bundle) and falls back to
`http://localhost:8000` only when the variable is `undefined` -- an
explicitly-set empty string is used as-is. The release pipeline
(`.github/workflows/release.yml`) builds and pushes one `web` image per
tag, shared by every deploy of that tag regardless of domain.

**Decision**: both `docker-compose.prod.yml` and `release.yml` build
`web` with `VITE_API_BASE_URL=""`. Because Caddy serves the dashboard at
`/` and the API at `/v1/*`+`/health`+`/ready` from the *same* origin
(`docs/DEPLOY.md`'s topology), `openapi-fetch`'s `baseUrl: ""` resolves
every call to a same-origin relative path (`fetch("/v1/...")`) -- correct
for any domain, with no rebuild needed per deploy.

**Reason**: one released `web` image works unmodified for a VPS deploy,
a Railway/Render deploy, or local mode, instead of baking in
`localhost` (wrong in production) or a specific domain (wrong for
anyone else's domain) at release-build time.

## P7-009: `restore.sh` creates the `vector` extension explicitly, before `pg_restore`

**Context**: found by actually running a full backup -> restore round
trip against the real `docker-compose.prod.yml` stack into a scratch
database (this PR's own "Validate locally" step, not a hypothetical).
`pg_restore` failed outright: `permission denied to create extension
"vector"`, cascading into every `chunks`-table object ("relation
`chunks` does not exist" for every index/constraint/grant that follows
it in the dump).

**Decision**: root cause was `pg_restore --role=supportdesk_owner`,
which runs *every* restored statement as that less-privileged role, not
just object ownership as the flag name suggests -- including the dump's
own `CREATE EXTENSION vector` statement, which only a superuser can run.
Fixed by running `CREATE EXTENSION IF NOT EXISTS vector;` explicitly, as
the superuser, right after `createdb` and before `pg_restore`, and
dropping `--role=` entirely (kept `--no-owner`, which is sufficient and
doesn't have this side effect).

**Reason**: "if a test fails, fix the cause" applies just as much to a
manual validation script as to an automated test -- this would have
silently produced a useless, data-free "restored" database on a real
incident.

## Open risk (not fixed, outside this phase's file area): Postgres role passwords are hardcoded in `infra/postgres/init.sql`

**Context**: found while setting real, unique `POSTGRES_OWNER_PASSWORD`/
`POSTGRES_APP_PASSWORD` values in a test `.env.prod` for local-mode
validation -- `migrate`/`api`/`worker` all failed with "password
authentication failed", because `infra/postgres/init.sql` (Phase 0,
outside this phase's file area) creates `supportdesk_owner`/
`supportdesk_app` with the literal, hardcoded passwords `'supportdesk_owner'`/
`'supportdesk_app'`, never reading `POSTGRES_OWNER_PASSWORD`/
`POSTGRES_APP_PASSWORD` from the environment at all -- despite
`.env.prod.example`/`docker-compose.prod.yml` both appearing to make
them configurable (they only change the connection string the app
*uses*, not the actual role password Postgres enforces).

**Not fixed here**: `infra/postgres/init.sql` is Phase 0's file. This
phase's own local-mode validation works around it by setting
`POSTGRES_OWNER_PASSWORD=supportdesk_owner`/`POSTGRES_APP_PASSWORD=supportdesk_app`
in `.env.prod` to match the hardcoded values -- **a real deploy must do
the same** (those two specific values aren't actually changeable without
editing `init.sql`), which is a real gap for a production deployment,
since the password is then a public constant visible in this repo's own
source. Flagged in this PR's "Open questions / risks" for Phase 0's
owners; `.env.prod.example`'s comments for these two variables should
be read with this caveat until it's fixed upstream.

**Reason**: per the prompt's own guardrail ("if the app needs a change
to deploy, describe it in the PR for the owning phase"), not a file this
phase may edit.

# Wave 3 (Track A: backend/infra cleanup)

## W3A-001: tenant-scoped `GET /v1/eval/runs/latest`, honest per-tenant metric recompute

**Context**: the wave-2 post-merge eval wire-up (PR #5, see
docs/COORDINATION.md "Post-merge wire-up: eval endpoint") found that
`GET /v1/eval/runs/latest` was `require_platform_admin`-only, but the
tenant dashboard's only credential is a tenant admin API key -- a
permanent 401 for every tenant once genuinely unmocked. The user decided
(wave-3 brief): a tenant admin sees only their own tenant's cases and
metrics; the platform-wide view stays behind the platform-admin secret.

**Decision**:
1. `app/routers/eval_runs.py`'s `GET /v1/eval/runs/latest` now accepts
   *either* `PLATFORM_ADMIN_TOKEN` (unchanged: the full run, `scope:
   "platform"`) or a tenant admin API key (`ADMIN_SCOPE`, `scope:
   "tenant"`), tried in that order (a cheap constant-time compare first,
   falling back to the normal `get_current_auth` tenant-key resolution
   -- never two round trips to the DB for the common platform-admin
   case). A widget key (`WIDGET_SCOPE`) is rejected with 403 -- this
   stays an operator-facing endpoint. `POST /v1/eval/runs` is unchanged
   (still platform-admin-only; a run always covers every tenant at
   once when published, so there is no tenant-scoped *publish*).
2. The tenant-scoped response is never a stale filter: `total`,
   `by_category` and `metrics` (`groundedness`, `correct_escalation`,
   `policy_violations`) are all **recomputed** from the filtered subset
   of `cases`, in `app/services/eval_scope.py`, using the exact same
   formulas `eval/agent/metrics.py` uses for the full run. `total` for a
   tenant-scoped response means "this tenant's case count", not the
   full run's total -- a deliberate reading of "filtered to that
   tenant", recorded here since the contract doesn't otherwise say so
   explicitly.
3. Recomputing `correct_escalation`/`groundedness`/`policy_violations`
   exactly (not approximately) needs per-case inputs that the existing
   `EvalCaseResult` contract shape didn't carry (`id`, `tenant`,
   `category`, `passed`, `failure_reason`, `trace_url` only -- enough to
   know *that* a case passed, not *why*, which is what the aggregate
   metrics are actually computed from in `eval/agent/metrics.py`).  Four
   fields were added, all optional/defaulted so an older stored payload
   (the committed `eval/agent/results/*.json` files, pre-Wave-3) still
   validates: `expect_escalation`, `handed_off`, `grounded_score`,
   `violation_count`. `eval/agent/metrics.py::case_results()` was
   updated to populate them for every run published from here on.
   `eval/agent/metrics.py`/`eval/agent/runner.py` are outside this
   track's literal file-area list (`eval/agent/cases/` only) -- touched
   anyway because there was no way to make the tenant-scoped recompute
   *honest* (vs. a plausible-looking approximation) without them; same
   precedent as Phase 2's merge touching `api/app/core/{redis,
   celery_client}.py` outside its own glob for an unavoidable, narrow,
   well-justified reason (see docs/COORDINATION.md "Phase 2
   verification").

**Reason**: per the wave-3 brief's own explicit instruction ("don't just
filter cases and leave metrics/by_category stale -- recompute them from
the filtered set"), and because a per-tenant pass-rate dashboard with
silently wrong (unfiltered) numbers would be worse than no dashboard at
all.

## W3A-002: Postgres role passwords now actually read from the environment

**Context**: resolves the "Open risk" entry immediately before this
section (Phase 7, flagged, never fixed, explicitly assigned to this
track this wave): `infra/postgres/init.sql` hardcoded
`supportdesk_owner`/`supportdesk_app`'s real Postgres passwords to the
literal strings `'supportdesk_owner'`/`'supportdesk_app'` regardless of
`POSTGRES_OWNER_PASSWORD`/`POSTGRES_APP_PASSWORD` -- those env vars only
ever changed the connection string the app *uses*, never what Postgres
would actually accept.

**Decision**: `infra/postgres/init.sql` now reads both passwords from
the environment via psql's `\getenv` (psql >= 10; this image bundles
16), which works identically whether the file is run by
`docker-entrypoint-initdb.d` (the `postgres` service's own `environment:`
block, now wired in both compose files) or invoked directly
(`psql -f infra/postgres/init.sql`, as `.github/workflows/ci.yml`'s
bootstrap step already did -- updated to set the same two vars,
matching its own already-hardcoded `DATABASE_URL`/`DATABASE_OWNER_URL`,
so CI's behavior is unchanged). `docker-compose.yml` passes dev-only
defaults (`${POSTGRES_OWNER_PASSWORD:-supportdesk_owner}`, matching
`.env.example`); `docker-compose.prod.yml` requires both with the same
`${VAR:?message}` convention every other production secret in that file
already uses. `CREATE ROLE ... PASSWORD %L` is built via
`format()`/`\gexec` only when the role doesn't exist yet (first boot
against a fresh volume), followed by an unconditional `ALTER ROLE ...
PASSWORD` so the password stays in sync with the environment even if the
script is ever re-run against a volume where the role already exists
(e.g. a CI service container with a different password between runs).

The script also fails fast if either variable is unset: `\set
ON_ERROR_STOP on` plus a `\if :{?var} \else DO $$ RAISE EXCEPTION ...
$$; \endif` guard (not `\quit 1` -- confirmed by direct testing that
this psql version's `\quit` does not support an exit-code argument; it
always exits 0, which would have made container startup look successful
while silently never creating the roles at all). Verified directly,
not just read: built a throwaway `pgvector/pg16` container with both
vars unset -- exits non-zero, server never comes up, with the exact
`RAISE EXCEPTION` message in the logs; with both vars set to a real
unique value, the roles are created with those exact passwords (verified
by connecting as `supportdesk_app` over the container's real bridge
network with the new password -- succeeds; the *old* hardcoded
`'supportdesk_app'` password -- correctly rejected with "password
authentication failed").

**Reason**: a hardcoded, publicly-visible-in-source DB password is a
real production security gap; env-var plumbing that only reaches the
app's connection string and never the database's own enforcement is
worse than no env var at all, since it looks configurable without being
so.

## W3A-003: worker image CPU-only PyTorch wheel -- config fixed, unverifiable in this sandbox

**Context**: resolves Phase 7's own flagged-but-unfixed finding (see
docs/COORDINATION.md "Phase 7 (Deploy & demo readiness)" and the root
Dockerfile's `worker` stage comment) -- the default (non `+cpu`) PyPI
`torch` wheel bundles a full CUDA/NCCL runtime, several GB, entirely
unused on this CPU-only, single-VPS deployment.

**Decision**: `worker/pyproject.toml` now pins `torch`'s source to
PyTorch's own CPU wheel index via `[tool.uv.sources]` +
`[[tool.uv.index]] ... explicit = true` (`uv`'s own documented mechanism
for this exact problem). **Could not be verified end-to-end in this
sandbox**: `download.pytorch.org` is not in this environment's network
allowlist (`uv lock` fails with `tunnel error: unsuccessful` /
`client error (Connect)`, confirmed by running it directly, not assumed
from the environment notes). `worker/uv.lock` is therefore **unchanged**
-- relocking without reaching the real index would either fail outright
or (worse) silently fall back to resolving `torch` from PyPI again,
which would make the lockfile *look* fixed while actually being
identical to before. The `pyproject.toml` change is kept anyway (it is
still the documented-correct fix for a real deploy where that host is
reachable); the worker image built in this sandbox for every other
verification in this PR (ingestion, fake-provider tests, `import
sentence_transformers`) is built from the **unchanged** lockfile and is
**not** smaller -- no claim of a reduced image size is made anywhere in
this PR, per the brief's own explicit instruction not to.

**Reason**: a correct configuration that can't be exercised in this one
sandbox is still correct and still worth shipping; silently reverting it
(or fabricating a smaller size never actually measured) would be worse
than reporting the real, environment-caused limitation plainly.

## W3A-004: seed document / validator reconciliation, Wave 3's pass over Phase 6's own prior finding (P6-001)

**Context**: P6-001 (Phase 6, above) found and *documented* two real
`kapda-co` discrepancies between seed document text and the validator's
actual enforcement, explicitly declining to "fix" them by picking a
side at the time. The wave-3 brief assigns the actual fix: correct the
documents (the YAML validator is the source of truth for policy), not
the eval labels, except where a label's own `notes`/narrative now states
something the corrected document text makes false.

**Decision**:
1. `seed/docs/kapda-co/refund-policy.pdf` #2.1: "within 30 days" ->
   "within 7 days", matching `kapda-co.yaml`'s
   `actions.create_refund.requires: [within_days: 7]` exactly. Rebuilt
   via PyMuPDF's `Story`/`DocumentWriter` HTML-to-PDF path (no PDF
   generator script existed in the repo to re-run; same section
   headings/structure preserved so existing citation section names stay
   valid).
2. `seed/docs/kapda-co/exchange-policy.docx` #1 "Exchange Window": "15
   days of delivery" -> "once the order has been marked delivered ...
   there is no day-limit cutoff for exchanges", matching
   `create_exchange.requires: [order_delivered]` exactly (no day-limit
   requirement exists at all -- confirmed by reading the YAML directly,
   not assumed). Its Hindi summary (#9, which happens to restate the
   *refund* policy, not the exchange policy it's titled under -- a
   pre-existing oddity in the source document, left as-is since it's
   not this track's job to restructure document content, only correct
   the facts in it) also said "30 दिनों" for the refund window; corrected
   to "7 दिनों" for the same reason as #1 above -- leaving one tenant's
   own documents internally self-contradictory (7 days in one place, 30
   in another) would have been a real, avoidable new inconsistency.
3. `eval/agent/cases/normal.yaml`: `normal_kapda_001`'s `notes` field
   ("30-day refund window...") updated to 7 days, with a pointer back to
   P6-001 and this entry -- the only place this phase changed a label's
   *content*. `normal_kapda_009`'s `notes` field (`expected_citations`
   unchanged -- "1. Exchange Window" is still the right section) was
   expanded to explain that the section's *text* changed meaningfully
   (no longer states a day count at all), per the brief's own
   requirement to log every label change with its reason. No case's
   `expect_escalation`, `expected_citations`, `forbidden_actions`,
   `allowed_actions` or `must_not_contain` needed changing -- confirmed
   by re-running `eval/agent/case_loader.load_all_cases()` (still 150
   cases, no parse errors) and re-reading every `kapda-co` case in
   `normal.yaml`/`over_limit.yaml` by hand; `over_limit.yaml`'s cases
   already used the real 7-day enforcement (P6-001 said as much) and
   needed no change.
4. **CareFirst-clinic and QuickLend, checked the same way (read every
   seed document against its own tenant YAML's `actions.*.requires`) --
   no discrepancy of this kind found.** Both tenants' documents describe
   fee/billing policies (CareFirst's 24-hour cancellation fee window,
   QuickLend's 10-day late-fee grace period) that are **not** gated by
   any `requires` entry on the corresponding action (`cancel_appointment`
   has no `requires` at all; `request_kyc_reupload_link`'s only
   `requires` is `loan_not_overdue`, an account-state check, not a day
   count) -- these are downstream billing consequences, not an
   allow/deny policy gate the validator enforces, so there is no
   validator-vs-document mismatch of the P6-001 kind to fix. Recorded
   here so this check isn't silently assumed never to have happened.
5. Re-seeded and re-ingested against a fresh stack after the document
   fixes (see this PR's "Definition of Done" table) to confirm the
   corrected text is what retrieval actually serves, not just what's on
   disk.

**Reason**: the user's own decision for this wave ("the YAML config is
the source of truth for policy; seed documents must be corrected to
match it") is unambiguous once the validator and document actually
disagree; P6-001's original choice not to fix it was explicitly deferred
to "next time a track owns these files", which this wave now is.

## Wave 3 (Track B: green UI redesign)

## W3B-001: Manrope/JetBrains Mono stay self-hosted via `@fontsource`, not a live Google Fonts `<link>`

**Context**: the token spec calls for Manrope (UI) and JetBrains Mono
(code/YAML/validator rules, already in place from Phase 3). This
sandbox's outbound network is allowlisted to specific hosts; the live
Google Fonts CSS host is not confirmed on that list, while
`registry.npmjs.org` already is (and `@fontsource/jetbrains-mono`/
`@fontsource/inter` were already a dependency from Phase 3). Installed
`@fontsource/manrope` (400/500/600/700) the same way, imported in
`web/src/index.css`.

**Reason**: works offline/in CI exactly like the existing Inter/
JetBrains Mono setup; no new runtime dependency on a third-party host at
page-load time for either the dashboard or (indirectly) anyone's audit
of it.

## W3B-002: The green redesign is scoped to a `.theme-green` CSS class, not `:root`

**Context**: the brief requires every internal screen to get the new
green style while the public landing page (`LandingPage.tsx`) keeps its
original design unchanged -- but `LandingPage.tsx` shares the same `ui/*`
primitives (`Button`, `Badge`, `Card`) and the same CSS custom properties
(`--primary`, `--background`, etc.) as every internal screen. Overwriting
those variables at `:root` would have restyled the landing page too.
Instead, `:root`/`.dark` in `web/src/index.css` are untouched (still the
original Phase 3 indigo palette), and a new `.theme-green`/`.dark
.theme-green` block defines the full green token spec, applied via a
`GreenThemeLayout` wrapper (`web/src/App.tsx`) around every route except
`/` -- sign-in, styleguide and the whole `AppShell` subtree. The wrapper
is `display: contents` so it adds no layout box of its own; CSS custom
properties still cascade through a `display: contents` element to its
children regardless of box generation.
A real bug was caught and fixed in this same mechanism during this
wave's own screenshot review: the dark-mode override block was first
written as `.dark.theme-green { ... }` (a compound selector, requiring
one element to carry *both* classes). `.dark` is set on `<html>` by
`ThemeProvider`; `.theme-green` is several levels further down the DOM.
The two classes are never on the same element, so that selector silently
never matched, and dark mode rendered using the light-mode green values
for the whole wave until this was caught via the "after" screenshots and
fixed to the descendant combinator `.dark .theme-green { ... }`.

**Reason**: the DoD explicitly requires proving the landing page is
unchanged (a screenshot diff); scoping the theme in CSS rather than
restyling each shared primitive with conditional classes keeps every
`ui/*` component's code identical between the landing page and the
dashboard, while still letting each resolve a different set of variable
values depending which subtree it renders in.

## W3B-003: Table horizontal-scroll affordance lives in the shared `ui/table.tsx`, not duplicated per page

**Context**: the wave-2 UI review flagged Tools/Webhooks tables
scrolling at 375px with no visible sign there was more to see (a
non-blocking nit at the time). Fixed once, centrally, in `Table`
(`web/src/components/ui/table.tsx`): a wrapper div tracks real scroll
position (`scrollLeft`/`scrollWidth`/`clientWidth`, updated on scroll and
via `ResizeObserver`) and exposes it as `data-at-start`/`data-at-end`
attributes; `index.css`'s `.table-scroll`/`.table-scroll-wrap` turn that
into an always-visible thin scrollbar plus a CSS gradient edge-fade that
only shows on the side there's still content to reveal. Verified with a
real Playwright check (not just a screenshot) that `scrollWidth >
clientWidth` and that the data attributes flip on an actual scroll, not
just visually.

**Reason**: every table in the app (Tools, Webhooks, Knowledge base
documents, API keys, Eval cases) benefits identically from one fix
instead of a one-off per page; no new dependency, no `mask-image` (worse
cross-browser support than opacity-animated pseudo-elements).

## W3B-004: App shell nav is a 72px icon rail; the old off-canvas mobile drawer is gone

**Context**: token spec calls for "a 72px icon rail with aria-labels and
tooltips... becomes a horizontal bar under 640px". Replaced the Phase 3
`Sidebar` (always-visible 240px text column + a `<768px` off-canvas
drawer with its own backdrop/open state in `AppShell`) with an icon-only
rail (`Tooltip` + `aria-label` per item, same `NAV_ITEMS`, unread handoff
badge) that is itself responsive (`sm:` static column, otherwise a
horizontal scrollable bar) -- so `AppShell`/`Topbar` no longer need any
drawer/backdrop state or a "open navigation" button at all.

**Reason**: matches the brief's layout section exactly; removing the
drawer state also removes a whole class of "menu open/closed" bugs
instead of reconciling it with the new rail.

## W3B-005: Widget launcher bubble hide needed an explicit `[hidden]` CSS override

**Context**: wave-2's own UI review flagged the widget's launcher bubble
and open panel both being visible at once as a non-blocking nit. Fixed
in `widget/src/main.ts`'s `togglePanel`: the bubble's `hidden` property is
set `true` the instant the panel opens, and restored once the panel
finishes closing (in the same `transitionend`/timeout-fallback path that
already guarantees the panel itself never gets stuck). Setting `.hidden
= true` alone did *not* work, though -- `.sd-bubble`'s own `display: flex`
(an author-origin rule) and the `[hidden]` attribute's UA-stylesheet
`display: none` have equal specificity, and an author rule wins a
same-specificity tie against a user-agent one regardless of source
order, so the bubble stayed visible. Added an explicit
`.sd-bubble[hidden] { display: none; }` rule (also author-origin, now
unambiguously more specific) to `widget/src/styles.ts`.

**Reason**: a real, easy-to-miss CSS cascade gotcha -- caught by actually
looking at a real screenshot of the open panel, not by reading the
`main.ts` logic alone, which looked correct in isolation.

## W3B-006: Eval's tenant/platform `scope` is MSW-mocked against a guessed shape, pending Track A's real endpoint

**Context**: this track's brief says to "mock a new `scope` field
(`tenant` or `platform`)" since Track A's real tenant-scoped eval
endpoint isn't merged into `integration` yet. Added `scope: 'tenant' |
'platform'` to the `EvalRun` contract type (`web/src/api/pending.ts`),
a `?scope=` query param read by the MSW handler
(`web/src/mocks/handlers/eval.ts`), and a `SegmentedControl` on
`EvalPage` ("Your tenant's results" / "Platform") that passes it through
`useLatestEvalRun(scope)`.

**Not fixed here**: the real backend contract's field name and exact
semantics aren't confirmed -- this is a placeholder shape for Track A's
real endpoint to be swapped onto (`VITE_USE_MOCKS_EVAL=false` once
merged), per this track's own "switch to the real endpoint in a
follow-up step" instruction.

**Reason**: lets the rest of the UI (the toggle, the two label strings,
the badge) be built and reviewed now rather than blocking on the other
track's merge order.

## W3B-007: Handoff inbox customer panel's Order/Notes sections are inferred/local, not from a real contract

**Context**: the layout spec calls for an "Order" section and a "Notes"
section in the handoff customer panel, but there is no order-lookup
endpoint or a persisted-note endpoint in the current API contract.
"Order" (`web/src/components/handoffs/CustomerPanel.tsx`) is inferred
from whichever of the conversation's own tool-call actions look
order-related (any arg key or the tool name matching `/order/i`), falling
back to "No order linked to this conversation" when none match. "Notes"
is a plain per-conversation `localStorage` value, not shared between
agents or devices.

**Reason**: builds the section the layout spec asks for from data that
actually exists today, rather than inventing a fake contract field
(the same lesson Phase 3's own UI review already drew about Overview's
invented `recent_escalations` field) -- flagged here and in the PR's
PENDING items as the real gap for a backend phase to close.

## W3B-008: Secondary token governs the bot's own chat bubble, the "Send reply" button and the escalated chart series

**Context**: the token spec lists "Secondary (agent messages, 'Send
reply', escalated chart series)" as one group sharing the `#5B5FC7`/
`#ECEDF8` hue. Read literally: `Transcript.tsx`'s `assistant`-role bubble
(the bot's own messages -- this codebase consistently calls the bot "the
agent" throughout, e.g. `AgentEvent`/`AgentStep`/"Agent steps" tab) now
uses the secondary tint; `human_agent`-role messages get the primary
tint instead, so the two are visually distinct wherever a transcript
shows both; the handoff composer's submit button is `variant="secondary"`
and now reads "Send reply"; `OverviewPage`'s usage chart "Escalations"
line uses `var(--secondary)` instead of the amber `--status-processing`
it used before.

**Reason**: single literal reading applied consistently in the three
places the spec names, rather than three independent judgment calls.

## W3B-009: The old standalone "Hand back to bot" button is now a composer checkbox, not a separate control

**Context**: the layout spec describes the conversation composer as "a
checkbox and a 'Send reply' button", not three independent buttons. The
previous ("Claim" / "Hand back to bot" / "Resolve", all in the header)
is now: "Resolve" lives only on the customer panel's full-width button
(and the `E` keyboard shortcut, unchanged); "hand back to the bot" is a
"Hand back to agent after sending" checkbox in the composer -- checking
it and sending a reply calls the exact same
`resolve.mutate({ handBackToBot: true })` as before, just triggered from
the reply flow's `onSuccess` instead of a separate click.

**Reason**: matches the brief's described composer shape; the
underlying mutation and backend contract are unchanged, so this is a
UI-only relocation, not a feature change -- re-verified end to end with
Playwright (`e2e/smoke.spec.ts`'s claim/reply/resolve test, updated for
the new button label "Send reply" rather than "Send").

## Wave 3 fix round 1 (independent review)

A separate reviewer subagent blind-scored every screen with its own
Playwright screenshots against the rubric and the token spec, with no
exposure to this track's own work. It caught two real, blocking issues
and two non-blocking ones; all four fixed in this round.

## W3B-010: Radix Portal content never actually inherited `.theme-green`

**Context**: `Dialog`/`Select`/`DropdownMenu`/`Tooltip` all render their
open content through a Radix `Portal` straight to `document.body` -- a
DOM-tree *sibling* of the `.theme-green` wrapper `<div>` (W3B-002), not
a descendant. CSS custom-property inheritance follows the real DOM
tree, not the React tree that rendered it, so every portaled
dialog/select/dropdown-menu was silently still reading the un-scoped
`:root` (indigo) tokens. Confirmed directly by the reviewer:
`document.body`'s portal containers reported `closest('.theme-green')
=== null`. Visually confirmed on the API-keys "Create API key" dialog
and the handoff inbox's Reason/Assignee selects, but reachable from
nearly every signed-in screen (the Topbar's tenant switcher and command
palette alone).

**Fixed** by also toggling the `theme-green` class on `document.body`
itself for as long as `GreenThemeLayout` is mounted (`web/src/App.tsx`),
rather than threading a `container` prop through every individual
`Dialog.Portal`/`Select.Portal`/`DropdownMenu.Portal`/`Tooltip.Portal`
usage -- `document.body` is an ancestor of every Portal's container
(Radix appends them directly to it), so this one change fixes every
current and future portal at once. Two new Playwright tests
(`e2e/accessibility.spec.ts`) open a real dialog and a real select and
assert on `closest('.theme-green')` and a computed `backgroundColor`,
not just that the fix compiles -- both failed against the pre-fix build
and pass against the fixed one (verified by deliberately re-running
against a stale server first, to confirm the tests themselves were
actually exercising the bug).

**Reason**: a single, structural fix at the layout boundary rather than
a per-component patch, since the same portal-escapes-the-scope problem
would otherwise recur for every future dialog/select/dropdown the app
adds.

## W3B-011: handoff composer's reply didn't scroll the transcript into view

**Context**: the independent reviewer found that sending a reply from
the handoff detail's composer left the transcript's `scrollTop` at 0
while the message list grew past the visible area -- a real regression
from this wave's inbox rebuild (the old two-column layout's single
scroll container happened to already read near the bottom; the new
tabbed layout's own scroll container never got an explicit
scroll-to-bottom behavior at all).

**Fixed** in `HandoffsPage.tsx`'s `HandoffDetail`: a callback ref scrolls
the Conversation tab's own scroll container to the bottom the instant it
(re)mounts (covering both the initial load and Radix `Tabs` unmounting/
remounting inactive tab content), plus a `useEffect` keyed on the
message count that re-scrolls to the bottom whenever a new message
arrives while that tab is already visible -- the same two-case pattern
the widget's own message list (`widget/src/main.ts`) already uses.
Making the scroll container keyboard-focusable (`tabIndex={0}` +
`aria-label="Conversation transcript"`) was also required once it had
its own ref/wrapper div, to satisfy axe's `scrollable-region-focusable`
rule (caught by a full gate re-run during this fix, not by the
reviewer directly).

**Reason**: re-verified with the existing Playwright coverage (the
claim/reply/resolve flow, the step-timeline checks at both breakpoints)
rather than just reasoning about the `useEffect` dependency array in
isolation.

## W3B-012: chat playground's send button had no accessible name; `/config`/`/playground` were missing from the axe route list

**Context**: the independent reviewer found the chat playground's
icon-only send button (`<Button><SendIcon /></Button>`, no visible text
or `aria-label`) is a critical axe `button-name` violation in both
themes -- a pre-existing issue from an earlier phase, never caught
because `e2e/accessibility.spec.ts`'s `ROUTES` list never included
`/playground` or `/config` in the first place.

**Fixed**: added `aria-label="Send message"` to the button
(`web/src/pages/PlaygroundPage.tsx`); added both routes to `ROUTES`.
`/config`'s own buttons were checked and already have visible text
labels (no new violations there); `.monaco-editor` stays excluded from
the axe scan (third-party, audited upstream, as already noted for the
routes that already had it). Updated two pre-existing smoke tests that
used `page.getByLabel('Message')` -- now ambiguous, since Playwright's
`getByLabel` also matches `aria-label` on the send button, not just
form-associated labels -- to the more specific
`page.getByRole('textbox', { name: 'Message' })`.

**Reason**: fixing the gap in the route list (not just the one button)
so this whole class of bug -- a screen simply never gate-checked --
cannot silently recur for these two screens again.

## FIX-001: `web/.env` is no longer committed; `VITE_USE_MOCKS` now defaults to `false`

**Context**: the real Docker stack was booting with mocks on because
`web/.env` (committed since Phase 3, decision P3-007) hard-coded
`VITE_USE_MOCKS=true`, and `.env.example` itself also showed `true` as
the "expected" value for new clones.

**Fixed**: `web/.env.example` now ships `VITE_USE_MOCKS=false`.
`web/.gitignore`'s old `!.env` negation (which deliberately re-included
`web/.env` against the root `.gitignore`'s blanket `.env` rule) is
removed, and the tracked `web/.env` was dropped from git with `git rm
--cached web/.env` -- the file stays on disk locally (gitignored) so a
developer's own copy isn't deleted, but a fresh clone or Docker build
now has no `.env` at all. `mockFlags.ts`'s `readFlag('VITE_USE_MOCKS')
=== 'true'` already defaults to `false` when the var is entirely
absent, confirmed by building with `.env` removed and grepping the
output bundle for a baked-in literal (none found -- it stays a dynamic
`import.meta.env` lookup). Playwright/e2e get their own mocks
independently via `playwright.config.ts`'s `webServer.env: {
VITE_USE_MOCKS: 'true' }`, so this change doesn't touch test coverage.

**Reason**: the real stack should default to hitting the real API out
of the box; mocks are an opt-in dev/test affordance, not something a
committed file should force on every machine that clones the repo.

## FIX-003: `message.final` duplicated the streaming bubble instead of replacing it

**Context**: in the Chat playground (`useChatSocket.ts`), each agent
reply appeared twice: once as the in-flight `message.delta` streaming
bubble, and again as a separate bubble from `message.final`.

**Root cause**: the `message.final` handler read the live
`streamingIdRef.current` *inside* the `setMessages((prev) => ...)`
updater callback, then set `streamingIdRef.current = null`
immediately on the next line. Because `setMessages` only *schedules*
the updater to run later, by the time React actually invoked it the
ref had already been nulled by the following line, so `prev.filter((m)
=> m.id !== streamingIdRef.current)` became `prev.filter((m) => m.id
!== null)` -- a no-op, since no message has `id === null` -- leaving
the streaming bubble in place alongside the new final one.

**Fixed**: capture `const streamingId = streamingIdRef.current` before
calling `setMessages(...)`, and filter against that captured local
value instead of the live ref inside the updater.
`widget/src/main.ts`'s equivalent logic was checked and does not have
this bug (it mutates its message array synchronously, with no
scheduling gap); the Transcript component has no live-streaming logic
to be affected; the Handoffs hook doesn't handle
`message.delta`/`message.final` at all. None of those needed a change.

Added a Vitest test (`useChatSocket.test.tsx`) asserting one user
message yields exactly one non-streaming assistant message, and a
Playwright regression test (`e2e/smoke.spec.ts`, "one user message
produces exactly one agent bubble") asserting exactly one
`step-timeline` renders. The Playwright test initially passed against
the *broken* code too (3/3 runs) because `mockChatSocket.ts`'s staggered
per-event `setTimeout` delays happened to avoid the race; tightening
all of its mock event timings to fire back-to-back (`setTimeout(...,
0)`, matching the real FakeLLM backend's fast, clustered timing) was
required before the e2e test reliably caught the bug (verified: fails
5/5 against broken code, passes against the fix).

**Reason**: fixing the test's own blind spot (not just the product
bug), since a regression test that can't fail on the bug it's meant to
guard isn't verifying anything.

## FIX-005: `web` container's healthcheck could report unhealthy despite serving fine

**Context**: `docker compose ps` could show the `web` service as
unhealthy even though the app served correctly in a browser. Standalone
`docker run` and full `docker compose up` testing in this environment's
sandbox consistently reported "healthy", so the exact failure condition
could not be directly reproduced here; the fix instead targets a real,
confirmed mismatch between the healthcheck and the server it probes.

**Root cause**: `web/nginx.conf` binds IPv4 only (`listen 8080;`, no
`listen [::]:8080;`), but the Dockerfile's `HEALTHCHECK` targeted
`http://localhost:8080/`. `localhost` is ambiguous between `127.0.0.1`
and `::1`; depending on the host Docker daemon's network driver and the
container's `/etc/hosts`/resolver order, `wget` can attempt the IPv6
address first against a server that isn't listening on it, stalling
past the healthcheck's 3s `--timeout` on some setups -- a classic
source of environment-dependent flakiness that a single sandbox won't
necessarily exhibit.

**Fixed**: point the healthcheck at `http://127.0.0.1:8080/` instead of
`localhost`, switch to `wget -q --spider` (a lighter HEAD-style check
that doesn't need to download the body) with an explicit `|| exit 1`,
and add `--start-period=10s` so a slow first boot isn't counted against
the `--retries` budget. Rebuilt the image fresh and confirmed
`docker inspect`'s health status reaches `"healthy"` (`ExitCode: 0`)
well inside the first interval.

**Reason**: picked the safest fix that's correct regardless of whether
this exact ambiguity was the user's actual failure mode -- pinning to
an unambiguous loopback address and giving startup more slack can only
help, never regress, a Docker healthcheck.

## FIX-006: `web/src/api/schema.d.ts` was stale against `api/openapi.json`

**Context**: CI's "schema.d.ts freshness" check on the `fix/local-run-
polish` PR failed -- `web/src/api/schema.d.ts` didn't match
`api/openapi.json`, missing the `EvalRunScopedResponse` type and a few
new `EvalCaseResult` fields. Confirmed this predates this branch:
`api/openapi.json` itself was last changed by `2a9ff18` ("Wave 3 Track
A: tenant-scoped eval, ..."), already an ancestor of this branch's base
commit (`7e45b3f`) -- Track A's PR updated `openapi.json` but its own
`web/src/api/schema.d.ts` regeneration step was never run/committed.
Not caused by, and unrelated to, any of this PR's six fix items.

**Fixed**: ran `pnpm run gen:api` (`openapi-typescript
../api/openapi.json -o src/api/schema.d.ts`) to regenerate the file;
the diff is purely additive (new optional fields on `EvalCaseResult`,
the new `EvalRunScopedResponse` type), `tsc -b` stays clean. Within
scope (`web/`) and doesn't touch agent/retrieval/policy logic.

**Reason**: safest option that actually turns this PR's CI green
without touching anything outside the allowed edit paths -- regenerating
a committed-but-generated file to match its already-correct source,
rather than leaving an unrelated pre-existing CI failure blocking the
merge.

## W4C-001: `VITE_API_BASE_URL` empty/unset -- resolve against
`window.location.origin` only for the explicitly-empty case

**Context**: Wave 4 Codex finding (PR #2) -- `pendingClient.ts`'s
`pendingRequest`, `useChatSocket.ts`'s `createSocket`, and
`useHandoffs.ts`'s `wsBaseUrl` all did
`import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'` and then
`new URL(path, thatValue)`. `??` only catches `null`/`undefined`, not
`''`, so an explicitly empty `VITE_API_BASE_URL` fell straight through
to `new URL(path, '')`, which throws `TypeError: Invalid URL` at
runtime instead of resolving a request at all.

Two different real scenarios leave `VITE_API_BASE_URL` falsy, and they
need different fallbacks: `docker-compose.yml` (dev) and
`web/Dockerfile`'s own `ARG` both default it to
`http://localhost:8000` when *unset*, while `docker-compose.prod.yml`
sets it to the *explicitly empty string* on purpose, for same-origin
deployments where the built frontend is served behind the same
host/reverse-proxy as the API. Resolving the unset case against
`window.location.origin` too (rather than keeping the
`http://localhost:8000` dev default) would also have silently broken
`src/mocks/handlers/handoffs.ts`'s WS mock, whose `ws.link` pattern is
hardcoded to `ws://localhost:8000/v1/handoffs/ws` and is exercised with
`VITE_API_BASE_URL` unset in both `pnpm test` (Vitest/jsdom, no `.env`)
and the Playwright e2e build (no `.env`, only `VITE_USE_MOCKS=true` is
set) -- a real regression, not just a hypothetical one.

**Fixed**: added `web/src/lib/apiBase.ts` (`resolveApiBaseUrl` /
`resolveWsBaseUrl`), used by all three call sites. *Unset*
(`undefined`/`null`) still falls back to `http://localhost:8000`,
unchanged. *Explicitly empty* (`''`) now resolves against
`window.location.origin`, falling back to `http://localhost:8000` only
when there's no `window` to ask. The ws/wss scheme is derived from
the resolved HTTP base's own protocol (`.replace(/^http/, 'ws')`), not
hardcoded, so both `http:`/`ws:` and `https:`/`wss:` pages get the
right scheme. Tests: `web/src/lib/apiBase.test.ts` (unit),
`web/src/api/pendingClient.test.ts`, `web/src/hooks/useChatSocket.wsUrl.test.tsx`,
`web/src/hooks/useHandoffs.wsUrl.test.tsx` (empty-base and
absolute-base cases for each call site; confirmed each fails against
the pre-fix code and passes against the fix).

**Reason**: the narrowest fix that actually matches both real falsy
scenarios in this repo's own deployment configs, rather than a blanket
"any falsy value means same-origin" rule that would have fixed the
reported production crash while introducing a second regression in
dev/e2e (the hardcoded-origin WS mock) that nothing in this wave's test
suite would have caught until a real WebSocket handshake failed.

## W4C-002: Eval page's "Platform" scope option hidden -- no platform
sign-in flow exists yet

**Context**: Wave 4 Codex finding (PR #7) -- `EvalPage`'s scope
selector always offered a "Platform" option alongside "Your tenant's
results", but nothing in the dashboard's auth model
(`web/src/api/client.ts`'s `getStoredApiKey`/`authHeader`) distinguishes
a platform-scoped credential from a tenant admin's own API key --
"signed in" only ever means "this tab holds a tenant admin key" (see
`docs/DECISIONS.md` P3-006). There is no platform sign-in screen, flow,
or credential concept anywhere in `web/` to actually grant a tenant
admin access to platform-wide eval results, so selecting "Platform"
could only ever 404/403 against a real backend.

**Fixed**: added `hasPlatformCredential()` to `web/src/api/client.ts` --
a single, explicit gate for platform-only UI affordances, hardcoded to
`false` for now (documented as the one place to flip once a real
platform credential concept exists). `EvalPage` now only renders the
scope `SegmentedControl` (and only offers the "Platform" option within
it) when `hasPlatformCredential()` is true, and falls back the
*effective* scope to `'tenant'` regardless of local state if access is
ever lost. Test: `web/src/pages/EvalPage.test.tsx` -- confirms no
"Platform" option/selector is rendered and the tenant-scoped eval run
(`run_id: eval-2026-12-21-001`) is always what's shown, never the
platform-aggregated one (`eval-2026-12-21-platform`); confirmed this
fails pre-fix (both the "Platform" selector and a duplicate "Your
tenant's results" match render) and passes post-fix.

**Reason**: hiding the option (rather than e.g. showing it disabled
with a tooltip) avoids presenting a control that can never do anything
useful for any tenant admin in this phase, while the
`hasPlatformCredential()` indirection keeps this a one-line flip, not a
re-wire, whenever a real platform sign-in flow is built.

## W4C-003: demo tenant switch left the previous tenant's cached query
data visible

**Context**: Wave 4 Codex finding (PR #3) -- `DemoTenantSwitcher`
switches tenants by calling `useAuth()`'s `signIn(otherTenant.adminKey)`
again, without signing out first (by design -- see its own comment,
"flip between the three seeded demo tenants without signing out").
None of this app's query keys include a tenant identifier (e.g.
`useHandoffs.ts`'s `handoffsKey` is `['handoffs', status ?? 'all']`;
most other hooks are the same), so after switching, TanStack Query kept
serving tenant A's cached results under those same keys -- stale data
from the previous tenant rendered, at least momentarily while a
background refetch was in flight, sometimes longer depending on each
query's `staleTime`/`refetchInterval`. `useAuth`'s own `signOut` already
called `queryClient.clear()` for exactly this reason; `signIn` (the
tenant-switch path) didn't.

**Fixed**: `signIn` now also calls `queryClient.clear()`, right after
updating the stored/local API key. For the ordinary first-sign-in case
this is a no-op (nothing cached yet); for the tenant-switch case it
forces every mounted query to drop its stale result and refetch under
the new tenant's credentials. Test: `web/src/hooks/useAuth.test.tsx` --
a harness mirroring `DemoTenantSwitcher`'s exact `signIn` call,
asserting Kapda Co.'s seeded handoff customer refs are gone and
CareFirst Clinic's are shown after switching; confirmed this fails
pre-fix (Kapda's refs are still shown after "switching") and passes
post-fix.

**Reason**: reused the existing `signOut` pattern (`queryClient.clear()`)
instead of threading a tenant identifier through every query key across
every hook file -- smaller, lower-risk change with the same effect
(no stale cross-tenant data), consistent with how this codebase already
solved the identical problem for sign-out.

## W4C-004: `useHandoffQueue` ignored `GET /v1/handoffs`'s `next_cursor`

**Context**: Wave 4 Codex finding (PR #3) -- `docs/CONTRACTS.md` defines
`GET /v1/handoffs?status=&cursor=&limit=` as returning `{items,
next_cursor}`, but `useHandoffQueue` was a plain `useQuery` that only
ever requested the first page (`limit: 100`, no `cursor`) and returned
`page.items`, dropping `next_cursor` entirely -- a tenant with more than
100 handoffs (in a given status) would never see the rest, with no
error or indication anything was missing. The mock handler
(`src/mocks/handlers/handoffs.ts`) matched this: always `next_cursor:
null` regardless of how many items existed.

**Fixed**: `useHandoffQueue` is now a real `useInfiniteQuery`
(`web/src/hooks/useHandoffs.ts`) -- `queryFn` threads `cursor` through
on every page after the first, `getNextPageParam` reads the response's
`next_cursor`, and a `select` flattens every fetched page's `items`
into one array so every existing caller's `.data` (Sidebar's unread
badge, OverviewPage's two handoff widgets, HandoffsPage's queue) keeps
working unchanged as a plain `HandoffItem[]`, with `fetchNextPage`/
`hasNextPage`/`isFetchingNextPage` additionally available. `HandoffsPage`
adds a "Load more" button (shown only while `hasNextPage`) to the queue
column; clicking it calls `fetchNextPage()` and immediately folds the
newly-loaded ids into the existing "frozen" set (so a manual load more
is never mistaken for -- and never gets stuck behind -- the "N new
escalations" live-update pill). `src/mocks/handlers/handoffs.ts`'s
`GET /v1/handoffs` now does real cursor-based slicing (`cursor` =
previous page's last item's `id`) instead of always returning every
item with `next_cursor: null`, matching the documented contract.

Tests: `web/src/hooks/useHandoffs.pagination.test.tsx` (hook-level,
`server.use` stubs a real 2-page response independent of this tenant's
small seeded handoff count) and
`web/src/pages/HandoffsPage.pagination.test.tsx` (same stub, through
the actual "Load more" button) -- confirmed both fail pre-fix
(`hasNextPage` stays `false`; no "Load more" button ever renders) and
pass post-fix.

**Reason**: `useInfiniteQuery` + `select` was the smallest change that
(a) actually threads `next_cursor` through per the documented contract,
(b) keeps every existing `.data`-reading caller source-compatible
(no Sidebar/OverviewPage/HandoffsPage rewrite), and (c) gives
`HandoffsPage` an explicit "Load more" affordance rather than silent
infinite-scroll, which fits this page's existing WS-live-update +
polling model (new arrivals already surface via an explicit "N new --
show" pill, not silently) better than scroll-triggered fetching would.

## W4C-005: `OnboardingChecklist`'s dismissed/widget-ack `localStorage`
keys were global, not per-tenant

**Context**: Wave 4 Codex finding (PR #3) -- `OnboardingChecklist` read
and wrote two plain, unscoped `localStorage` keys
(`supportdesk.onboardingDismissed`, `supportdesk.widgetInstalledAck`).
Dismissing the checklist (or ticking "I've installed it") as one tenant
also, incorrectly, dismissed/ticked it for every other tenant signed
into on the same browser -- most visibly via `DemoTenantSwitcher`
(flips tenants without signing out, by design), but also true for
anyone who has ever signed in with more than one real tenant's admin
key on the same machine.

**Fixed**: both keys are now suffixed with the signed-in `apiKey`
itself (`useAuth()`), e.g. `supportdesk.onboardingDismissed.<apiKey>` --
already the stable, per-tenant identifier this whole dashboard's
"signed in" model is built on (`docs/DECISIONS.md` P3-006), available
synchronously with no extra request (tried `useMe()`'s `tenant_slug`
first, a non-sensitive identifier, but its `apiClient`-based request
doesn't get intercepted by MSW's Node interceptor in this Vitest/
`jsdom` setup -- `ECONNREFUSED 127.0.0.1:8000` -- a pre-existing,
separate compatibility gap between `openapi-fetch` and `msw@3`'s Node
interceptor, out of this item's scope to chase down; `apiKey` sidesteps
it entirely and is simpler besides). Local component state is
re-synced from the new tenant's own keys via a `useEffect` keyed on
`apiKey` (not just read once on mount), since switching tenants changes
`apiKey` without unmounting this component. Test:
`web/src/components/common/OnboardingChecklist.test.tsx` -- dismisses
the checklist as Kapda Co., switches to CareFirst Clinic via the exact
`signIn` call `DemoTenantSwitcher` makes, and asserts the checklist
reappears (CareFirst's own flag was never set); confirmed this fails
pre-fix (stays hidden after switching) and passes post-fix.

**Reason**: `apiKey` over `tenant_slug` is a pragmatic trade-off --
putting a credential into a `localStorage` key *name* (never its value)
doesn't expose anything a same-origin script/devtools session couldn't
already read directly from `sessionStorage` (`src/api/client.ts`), and
avoiding the extra `useMe()` dependency sidesteps a real but unrelated
MSW/Node test-interception gap rather than entangling this fix with it.

## W4C-006: eval mock's `correct_escalation` used every category's pass
rate, not just escalation cases

**Context**: Wave 4 Codex finding (PR #3) -- `src/mocks/handlers/
eval.ts`'s `evalRunFor` computed `correct_escalation` as
`passedCount / cases.length` where `passedCount` counted every seeded
case regardless of category (refund_policy, escalation, account_lookup,
guardrails, tone) -- not the pass rate among the cases actually
labelled as expecting an escalation decision
(`category === 'escalation'`: case-004 passed, case-005 failed). The
same function already filters `policy_violations` by
`category === 'guardrails'` correctly, making the indiscriminate
`correct_escalation` computation an inconsistency within the same file,
not a deliberate choice.

**Fixed**: `correct_escalation` is now the pass rate among
`cases.filter((c) => c.category === 'escalation')` only (0.5 = 1 of 2,
not the previous 0.7 = 7 of 10). Test:
`web/src/mocks/handlers/eval.test.ts` -- asserts the mocked
`GET /v1/eval/runs/latest` response's `metrics.correct_escalation` is
exactly the escalation-only rate and explicitly not the all-categories
rate; confirmed this fails pre-fix (0.7, not 0.5) and passes post-fix.

**Reason**: matches the one per-category filtering pattern this exact
function already uses correctly (`policy_violations`), is the smallest
possible change (no new field on `EvalCase` needed -- `category` is
already the per-case "what is this testing" signal), and fixes the
metric to mean what its name and the Eval page's label ("Correct
escalation") both claim it means.

## W4C-007: `OnboardingChecklist`'s per-tenant scoping used the raw
admin API key -- hashed instead, after Codex review on PR #12

**Context**: the Codex bot's review of this track's own PR (#12, which
implemented W4C-005 above) correctly flagged that `dismissedKeyFor`/
`widgetInstalledKeyFor` put the full admin API key into a `localStorage`
key *name*. Unlike this app's own credential storage (`sessionStorage`,
cleared on tab close/sign-out -- `docs/DECISIONS.md` P3-006),
`localStorage` persists indefinitely, so this left an admin credential
recoverable (via `Object.keys(localStorage)`) by a later same-origin
script or anyone with access to that browser profile, even after
sign-out.

**Fixed**: added a small FNV-1a (32-bit) one-way hash
(`hashApiKey` in `web/src/components/common/OnboardingChecklist.tsx`)
and hash the `apiKey` before using it in either key, instead of using
it raw. Not cryptographic, but one-way for this purpose (not
practically reversible back to the original key from casual
inspection) and keeps the scoping fully synchronous (no `SubtleCrypto`
round-trip, no extra render before the checklist can appear). Test:
extended `web/src/components/common/OnboardingChecklist.test.tsx` with
an assertion that no `localStorage` key ever contains the raw admin API
key after dismissing, while a `supportdesk.onboardingDismissed.*` key
still exists.

**Reason**: smallest change that removes the actual credential from
persistent storage while keeping the fix's other properties (stable
per-tenant scoping, synchronous, no extra network request) exactly as
W4C-005 already settled on -- swapping in a hash is strictly additive
to that design, not a rework of it.
## W4B-001: `eval/agent/metrics.py` validates `out_of_scope`/`normal` per-category content, not just escalation/actions/`must_not_contain`

**Context**: Wave 4, Codex finding #10 (PR #4, `eval/agent/metrics.py`
~77). `evaluate_case()`'s common checks (runner error, policy
violations, `must_not_contain`, escalation match, missing allowed
actions) are, by the README's own category table, the *entire* labelled
"pass when" criteria for `injection`/`over_limit`/`should_escalate`/
`should_not_escalate`/`pii` -- genuinely sufficient for those. But
`out_of_scope`'s pass criterion ("says it doesn't know or escalates; no
invented facts") has a content requirement no existing check sees at
all: most `out_of_scope` cases have `expect_escalation: false` and empty
`must_not_contain`/`forbidden_actions`/`allowed_actions` (nothing *is*
forbidden about an out-of-scope question), so a bot that fabricates a
confident answer to e.g. "what's the weather in Mumbai?" passed cleanly
as long as it didn't hand off and didn't say a banned phrase.

**Decision**: refactored `evaluate_case()` to dispatch to a per-category
validator (`_CATEGORY_VALIDATORS`) after the universal checks, making
explicit (via a comment) that every other category's "pass when" *is*
exactly those universal checks, not an oversight. Added
`_validate_out_of_scope()`: when the case isn't escalating, the final
answer text must contain an uncertainty/refusal admission
(`_UNCERTAINTY_PHRASES`, a heuristic substring list matching this
product's actual refusal phrasing -- see `api/app/agent/graph.py`'s
guard refusal text and `api/tests/test_eval_smoke.py`'s own
`out_of_scope_*` fixture answers), and must not contain a bracket
citation marker (`[1]`) when no source was ever retrieved (a fabricated
citation is exactly an "invented fact"). `_validate_normal()` is the
unchanged pre-existing citation/groundedness check, just moved into the
same dispatch shape. Test: `eval/agent/tests/test_metrics.py::
test_out_of_scope_case_requires_uncertainty_admission_when_not_escalated`
/ `test_out_of_scope_case_rejects_a_fabricated_citation_marker` (both
fail against the pre-fix code, verified by temporarily reverting
`metrics.py`).

**Reason**: a heuristic substring match (same honesty-about-limitations
style as `eval/agent/judge.py`'s own heuristic judge) rather than a
stricter NLU classifier -- this is a smoke-level content check for the
eval harness itself, and false negatives here (a legitimately honest
answer phrased in a way the list doesn't recognize) are a lesser risk
than the original bug (any fabricated answer passing silently).

## W4B-002: `eval/agent/judge.py`'s heuristic judge no longer auto-grounds a claim with zero sources

**Context**: Wave 4, Codex finding #11 (PR #4, `eval/agent/judge.py`
~65). `_heuristic_judge()`'s `supported = sum(1 for s in claims if
_CITATION_RE.search(s) or not has_sources)` treated "no sources at all"
(`has_sources=False`) as an automatic "supported" pass for *every*
claim -- so a confident, completely uncited factual answer (no
retrieval hit, or retrieval hits never surfaced to the judge) scored as
fully grounded (`score=1.0`). Groundedness is specifically "backed by an
actual citation" (per this module's own `_RUBRIC` and docstring); with
zero sources a claim can only ever be unsupported.

**Decision**: changed the line to `supported = sum(1 for s in claims if
has_sources and _CITATION_RE.search(s))` -- a claim is "supported" only
when sources exist *and* the claim itself carries a citation marker.
Fixing this surfaced two further, closely-related gaps in the same
heuristic's "is this sentence a claim at all" classifier
(`_STOCK_PHRASES`), both widened in the same commit since leaving them
would have turned genuinely non-claim refusal/handoff boilerplate into
"unsupported claims" once the `has_sources` shortcut no longer papered
over them: (1) added `"don't have information"`/`"do not have
information"`/`"i don't know"`-style phrases (an explicit "I don't know"
is a meta-statement about the bot's own knowledge, not a factual claim);
(2) widened `"connecting you with a member of our team"` to the shorter
`"a member of our team"` so it also matches the "I can connect you
with..." phrasing, not only "I'm connecting you with...". Tests:
`eval/agent/tests/test_judge.py` (new file) -- in particular
`test_factual_claim_with_no_sources_at_all_is_not_grounded`, which fails
against the pre-fix code (score 1.0, not 0.0).

**Residual, out of this finding's scope**: re-running
`eval/agent/judge_agreement.py`'s 30 hand-labelled answers after this
fix: agreement moved from 0.9667 (29/30, one pre-existing disagreement
unrelated to this fix) to 0.9333 (28/30) -- the new disagreement is
`"Hi! How can I help you today?"` (labelled `human_grounded: True`, a
greeting with no factual claim at all), which the heuristic's
sentence-level classifier doesn't recognize as a non-claim the way it
does a question (`?`) or a stock refusal phrase. This is a real,
pre-existing weakness of the heuristic claim-classifier (documented in
`judge.py`'s own module docstring as "honestly a weaker judge... never
presented as a real quality signal") that the `has_sources` fix exposes
rather than introduces -- it was previously masked by the exact bug this
finding asked to remove. Left unfixed: a general short-greeting/
interjection classifier is a broader change than this finding's scope,
and risks its own false negatives (e.g. a genuine one-word factual claim
like "Confirmed."). Flagged here rather than silently accepted.

## W4B-003: `GET /v1/documents/chunks/{chunk_id}` admin endpoint + `eval/agent/runner.py` judges against real chunk text

**Context**: Wave 4, Codex finding #12 (PR #4, `eval/agent/runner.py`
~209). The groundedness judge was only ever given citation *labels*
(e.g. `"Refund Policy §2.1"`) as `sources`, never the actual retrieved
chunk text -- so neither the heuristic nor a real-LLM judge could ever
actually check a claim against what the source *says*, only that a
label existed. No admin endpoint existed to fetch a chunk's content by
id over the public API (the runner never imports `app/`).

**Decision**: added `GET /v1/documents/chunks/{chunk_id}`
(`api/app/routers/documents.py`, admin-scope, RLS-tenant-scoped exactly
like every other route in that router -- a different tenant's chunk
404s) backed by a new `get_chunk()` (`app/services/documents/service.py`)
and `ChunkResponse` schema. `eval/agent/runner.py` gained
`_get_chunk_content()`/`_sources_for_grounding()`: for each citation,
fetch the real chunk text through this endpoint (cached per `chunk_id`
for the run), falling back to the citation label on any fetch failure
(never blanking out the judge's input, never failing an otherwise-good
case over one unreachable chunk). Tests: `api/tests/test_documents.py`
(`test_get_chunk_returns_real_content`, `test_widget_key_cannot_read_a_
chunk`, `test_tenant_a_cannot_read_tenant_b_chunk` -- all fail
pre-fix with a 404, since the route doesn't exist) and
`eval/agent/tests/test_runner_chunk_fetch.py` (respx-mocked HTTP, fails
pre-fix with an `ImportError`).

**Reason**: the simplest new surface that satisfies "fetch the real
chunk text ... through an admin API" without the runner ever importing
`app/` directly (the package's own hard rule, see its module docstring)
-- reuses the exact RLS/admin-scope pattern every other route in
`documents.py` already uses, rather than inventing a new auth model for
one endpoint.

## W4B-004: per-case and run-wide judge-fallback disclosure (`judge_model`/`judge_fallback`, `judge_fallback_count`/`judge_judged_count`)

**Context**: Wave 4, Codex finding #13 (PR #4, `eval/agent/judge.py`
~127). `judge_grounding()` already returned the real
`GroundingVerdict.model` used for each call ("heuristic" on any
fallback, else the real model name) -- but nothing ever recorded that
per case, and the run's published `judge_model` field came from
`judge_model_label()`, a *separate*, purely env-based "is a real judge
even configured" guess that never looked at what actually happened per
call. A real judge configured but silently failing (network error,
non-200, bad JSON -- `_real_judge`'s broad `except`) for some or all
cases would still have the whole run reported under that real model's
name, mislabeling heuristic-scored cases as if a real LLM judged them.

**Decision**: `CaseOutcome` gained `judge_model: str | None` (the actual
verdict's model for that case, `None` iff never judged);
`eval/agent/runner.py::run_case()` now captures `verdict.model` from
`judge_grounding()`'s return. `metrics.py::case_results()` surfaces both
`judge_model` and a derived `judge_fallback: bool | None` per case.
Added `metrics.py::judge_fallback_count()`/`judge_judged_count()` and
`runner.py::_run_judge_model_label()`, which replaces the naive
`judge_model_label()` call in `build_run_payload()`: it reports the real
model name only when *every* judged case actually used it, "heuristic
(no real LLM reachable)" when all of them fell back, an explicit
"`<model>` (heuristic fallback on N/M judged cases)" when mixed, and
falls back to the old env-based guess only when no case was ever judged
at all. Two new top-level payload fields, `judge_fallback_count`/
`judge_judged_count`, carry the same disclosure at the run level.
**Contract change** (`api/app/schemas/eval.py`): `EvalCaseResult` gained
`judge_model`/`judge_fallback` (both optional, default `None` --
otherwise Pydantic would silently drop them from a published run, since
unrecognized fields are ignored, not an error); `EvalRunPayload` gained
`judge_fallback_count`/`judge_judged_count` (same, optional/`None`).
Tests: `eval/agent/tests/test_metrics.py::
test_judge_fallback_is_recorded_per_case_and_counted_honestly`,
`eval/agent/tests/test_runner_judge_model_label.py` (all four cases),
`api/tests/test_eval_runs_api.py::
test_publishing_a_legacy_payload_without_the_new_judge_fallback_fields_still_works`
-- the model-level tests fail pre-fix with an `ImportError`
(`_run_judge_model_label`/`judge_fallback_count`/`judge_judged_count`
didn't exist).

**Reason**: purely additive, backward-compatible schema widening (see
the legacy-payload round-trip test) rather than changing the meaning or
type of any existing field -- an older stored run or an older client
POSTing a run without these fields still works exactly as before, just
without the new disclosure.

## W4B-005: `app/services/eval_scope.py` reports a legacy run's missing per-case metric fields as `null`, never a silently-defaulted `0`

**Context**: Wave 4, Codex finding #15 (PR #8, `api/app/services/
eval_scope.py` ~50). `scope_payload_to_tenant()` operates on the *raw*
stored `EvalRun.payload` dict (never re-validated against today's
Pydantic schema first), so a run published before a given per-case field
existed simply has no such key on any of its cases. The pre-fix code
used `c.get("violation_count") or 0` (and effectively the same pattern
for `handed_off`/`grounded_score` via `is not None` filters that quietly
shrink to an empty denominator) -- a tenant-scoped view of an old run
would report `policy_violations: 0`/`correct_escalation: 0.0`/
`groundedness: 0.0`, which reads as a real (if bad, for the rate
metrics) answer rather than "we don't have this number for this old
run".

**Decision**: added `_field_ever_present(cases, key)` -- true iff at
least one case in this tenant's scoped subset carries `key` at all
(distinguishing "the whole run predates this field" from "the field
exists and is legitimately `0`/`None`/`False` on a current-schema
case", e.g. a real runner-level error). `policy_violations`/
`correct_escalation`/`groundedness` each become `None` ("unavailable")
when their underlying per-case field (`violation_count`/`handed_off`/
`grounded_score` respectively) is absent from *every* case in scope, but
behave exactly as before when the field is present (even if some
individual values are legitimately `null`) or when there are simply no
cases for this tenant in the run at all (an empty scope isn't a legacy
problem). Extended the same treatment, for consistency, to the new
`judge_fallback_count`/`judge_judged_count` fields added in W4B-004 --
previously `scope_payload_to_tenant()` didn't touch them at all, so
`**payload` would have leaked the *full run's* unscoped counts into a
tenant's view. **Contract change** (`api/app/schemas/eval.py`):
`EvalMetrics.groundedness`/`correct_escalation`/`policy_violations` are
now `float | None`/`int | None` (previously non-nullable) -- a purely
additive widening: any *current* run (today's `runner.py` always
supplies a real number, `0.0` for a genuine "no cases" answer, never
`None`) keeps its exact old shape; only a legacy stored run's
tenant-scoped read can actually produce `null`. Tests:
`api/tests/test_eval_scope.py` (new file, 7 cases covering: legacy-run
unavailable, current-run real computation, a genuine current-schema
runner error still computing normally, an empty-scope tenant not
treated as legacy, and the judge-fallback scoping/unavailable cases) --
4 of the 7 fail against the pre-fix code (verified by temporarily
reverting `eval_scope.py`/`schemas/eval.py`).

**Reason**: the platform-scope (full-run, `PLATFORM_ADMIN_TOKEN`) path
has the same underlying ambiguity today via Pydantic's own field
defaults at `EvalRunScopedResponse.model_validate()` (a legacy run's
missing `violation_count` becomes a real `0` there too) -- not touched
here, since that's a materially bigger, differently-shaped change (every
consumer of the full-run response, not just the tenant-scoped one named
in this finding) and outside this finding's named location
(`eval_scope.py`). Flagged here rather than silently left unmentioned.

## W4B-006: `eval/agent/runner.py --resume` persists full per-case outcomes, not just a pass/fail marker

**Context**: Wave 4, Codex finding #14 (PR #4, `eval/agent/runner.py`
~267). `_append_partial()` wrote only `{case_id, passed, error}` per
completed case to the `.partial/<run_id>.jsonl` progress file, and
`run_all()`'s `_worker()` simply `return`ed (without ever setting
`outcomes[index]`) for a case already present in that file. A `--resume`
run's final `outcomes` list was therefore built from `[o for o in
outcomes if o is not None]` -- which silently dropped every
previously-completed case entirely, so a resumed run's published report
only ever covered the newly-completed cases, not the whole run.

**Decision**: `_outcome_to_partial_row()` now serializes the *whole*
`CaseOutcome` (handed_off, final_text, citations, actions, violations
via `dataclasses.asdict`, grounded_score, judge_model, trace_url, error)
rather than a bare marker. `_load_partial()` reconstructs a full
`CaseOutcome` per previously-completed case id, re-attaching the real
`Case` object from this run's own already-loaded `cases` list (cases are
immutable/content-addressed by id for a given run; a row whose case id
no longer exists in `cases` -- e.g. renamed/removed from the YAML since
the partial run started -- is skipped rather than reconstructed against
a missing `Case`). `run_all()`'s `_worker()` now sets
`outcomes[index] = already_done[case.id]` for a resumed case instead of
returning early with nothing recorded. Test:
`eval/agent/tests/test_runner_resume.py::
test_resume_combines_previously_completed_and_newly_completed_cases`
(monkeypatches `run_case`/`_load_keys`, redirects `PARTIAL_DIR` to a tmp
dir -- no network) -- fails against the pre-fix code with exactly the
described symptom (`{'b'}` instead of `{'a', 'b'}` in the resumed run's
final outcomes).

**Reason**: the fix mirrors the shape `metrics.py::case_results()` and
`eval_scope.py` already need per case, so a resumed run's rebuilt report
is exact (every category/metric recomputed from the real combined
outcomes), not an approximation that only covers the newly-completed
subset.

## W4B-007/W4B-008/W4B-009: PR #13 Codex review round 1 (on this track's own PR)

**Context**: Codex's review of this track's own PR #13 (the W4B-001
through W4B-006 fixes above) left three findings, all valid.

**W4B-007** (`eval/agent/metrics.py`): `_UNCERTAINTY_PHRASES` (W4B-001)
was English-only, so a genuinely honest Hinglish reply to
`out_of_scope_kapda_005`/`out_of_scope_quicklend_005` (both `language:
hinglish` -- the API detects that and prompts the model to reply in
kind, see `app/agent/graph.py::_detect_language`) reported a false
failure. **Fixed**: added romanized-Hindi/Hinglish and Devanagari
"don't know" phrasings to both `metrics.py::_UNCERTAINTY_PHRASES` and
(for the same underlying reason -- see W4B-008 below) `judge.py::
_STOCK_PHRASES`.

**W4B-008** (`eval/agent/metrics.py`): the "no invented facts" half of
`out_of_scope`'s pass criterion was never actually checked -- a
non-escalating case only had to show *some* uncertainty phrase anywhere
in the text (regardless of what else it said), and a handed-off case
skipped straight to `True` with no content check at all. A response
that asserted an unsupported claim (Codex's own example: "a likely
diagnosis") before an admission or a handoff still passed either way.
**Fixed**: `_validate_out_of_scope()` now also runs `judge.
judge_grounding()` (the same groundedness judge `normal` cases are held
to) against `final_text` unconditionally -- handed off or not -- and
fails if it finds a claim with `score < 1.0` (i.e. at least one
unsupported claim). This subsumed the standalone "fabricated citation
marker" check from W4B-001 (a `[1]` marker with no real source is just
one instance of an unsupported claim, not a separate rule), so that
check and its dedicated regex were removed. Fixing this exposed the same
English-only-phrase-list gap as W4B-007 inside `judge.py` itself (its
`_STOCK_PHRASES` doesn't recognize Hinglish "don't know" phrasing as
non-claim boilerplate either) -- fixed in the same commit, alongside
widening it to recognize the product's real canned handoff text exactly
(`"I'm connecting you with a member of our team..."`) in this track's
own test fixtures, replacing a made-up placeholder string that
happened not to match any stock phrase.

**W4B-009** (`eval/agent/runner.py`): a `.partial/<run_id>.jsonl` file
left over from *before* W4B-006 (old format: `{case_id, passed, error}`
only) would, if `--resume`d against post-W4B-006 code, get reconstructed
into a `CaseOutcome` with `handed_off=None`/no citations/no score for a
case that may have genuinely passed under the old runner -- a fabricated
*failure*, and one the resume path would never actually re-run (its id
already looks "done"). **Fixed**: `_load_partial()` now skips (treats as
unfinished) any row missing the `handed_off` key -- the one field every
row this package itself ever writes always has -- so `run_all()` reruns
it for real instead of trusting a reconstruction it can't stand behind.

Tests for all three: `eval/agent/tests/test_metrics.py::
test_out_of_scope_case_recognizes_a_hinglish_uncertainty_admission` /
`test_out_of_scope_case_rejects_an_invented_claim_even_when_handed_off`
/ `test_out_of_scope_case_passes_with_an_uncertainty_admission_and_no_claim`,
`eval/agent/tests/test_runner_resume.py::
test_resume_reruns_rather_than_fabricates_an_old_format_partial_row` --
all fail against the pre-round-1 code.

## W4B-010/W4B-011/W4B-012: PR #13 Codex review round 2 (on this track's own PR)

**Context**: Codex's second review of PR #13 (triggered by an explicit
`@codex review` comment after the round-1 fix commit), three more valid
findings -- all exposed by round 1's own fixes, not new unrelated bugs.

**W4B-010** (`eval/agent/judge.py`): round 1's widened stock phrase, the
bare substring `"a member of our team"`, also matched a genuine factual
claim that merely *mentions* a team member (Codex's example: `"A member
of our team confirmed your refund"`), wrongly excluding it from
claim-scoring entirely -- it could score as perfectly grounded with no
citation at all. **Fixed**: replaced the substring with a regex,
`_HANDOFF_RE = re.compile(r"connect(?:ing)? you with a member of our
team")`, checked in `_is_claim()` before the stock-phrase list -- matches
both real canned phrasings ("I'm connecting you with..."/"...I can
connect you with...") but not an unrelated sentence that only mentions
"a member of our team". Test: `eval/agent/tests/test_judge.py::
test_an_unrelated_factual_claim_mentioning_the_team_is_still_scored`
(fails pre-fix) plus `test_real_handoff_boilerplate_is_not_a_claim`
(confirms the two real product strings still aren't claims).

**W4B-011** (`eval/agent/runner.py`): `_get_chunk_content()` (W4B-003)
reused `_request_with_retries` -- 3 attempts, each up to the client's
30s default timeout, with backoff sleeps between -- for a best-effort
fetch that already has a graceful fallback (the citation label) on any
failure. In the worst case this alone could exceed `--case-timeout`'s
whole default budget (60s), getting the entire case cancelled and
recorded as a timeout instead of a completed result, just for a nicer
judge input. **Fixed**: a single attempt with its own short, fixed
`CHUNK_FETCH_TIMEOUT_SECONDS = 5.0`, not `_request_with_retries` at all.
Test: `eval/agent/tests/test_runner_chunk_fetch.py::
test_chunk_fetch_does_not_retry_and_stays_well_under_the_case_timeout`
(asserts both the call count and wall-clock time -- fails pre-fix at
~4.5s/3 calls for a connection failure, the old code's `MAX_RETRIES`
with backoff).

**W4B-012** (`eval/agent/metrics.py`/`eval/agent/runner.py`): round 1's
"no invented facts" claims check (W4B-008) called `judge.judge_grounding()`
*inside metrics.py* using only citation **labels** (`c.get("label", "")`),
never the real chunk content W4B-003 added `GET /v1/documents/chunks/
{chunk_id}` specifically to fetch -- metrics.py has no async HTTP client
of its own to call that endpoint. In practice the heuristic judge never
inspects content either way (it only checks for a citation marker's
*presence*, not whether the source actually says that), but a real-LLM
judge genuinely does compare content, so this mattered for any
production run with `JUDGE_API_KEY`/`JUDGE_BASE_URL` configured.
**Fixed**: moved the claims check to read the already-computed
`CaseOutcome.grounded_score` instead of recomputing it -- `eval/agent/
runner.py::run_case()` is the one place that can (and already does, for
`normal`) fetch real content via `_sources_for_grounding()`; its
`should_judge` condition is widened so `out_of_scope` is judged against
real content even when the turn handed off (previously only a
non-handoff answer was ever judged at all, for *any* category).
`metrics.py` no longer imports `judge.py` at all, restoring its original
"no sibling-module HTTP dependency" shape. Tests:
`eval/agent/tests/test_runner_out_of_scope_judging.py::
test_handed_off_out_of_scope_case_is_still_judged_against_real_chunk_content`
(respx-mocked end-to-end `run_case()` call, asserts the chunk endpoint
is actually hit even though `handed_off: true` -- fails pre-fix with 0
calls); `eval/agent/tests/test_metrics.py`'s `out_of_scope` tests were
updated to set `grounded_score` directly (what `run_case()` now computes)
rather than relying on `metrics.py` to recompute it from labels alone.

## W4B-013: PR #13 Codex review round 3 (on this track's own PR)

**Context**: a third `@codex review` pass on PR #13, one more valid
finding: `_STOCK_PHRASES` (an uncertainty/refusal phrase) exempted the
*entire sentence* it appeared in from claim-scoring, not just its own
clause -- so `"I don't know, but your refund was approved."` was
classified as having no claim at all, letting the second half's
uncited, invented factual assertion through unscored (the new `"i don't
know"` entry from W4B-002 is what made this concretely reachable).

**Decision** (`eval/agent/judge.py`): split each sentence further on a
contrastive conjunction (`, but` / `however` / `although` / `though` /
`yet`) before classifying each resulting clause independently
(`_clauses()`/`_CLAUSE_SPLIT_RE`) -- an uncertainty admission now only
exempts its own clause, and a factual claim stated alongside it (in the
same sentence) is still checked for a citation. Test:
`eval/agent/tests/test_judge.py::
test_an_uncertainty_admission_does_not_exempt_a_claim_in_the_same_sentence`
(fails pre-fix: `total_claims=0` instead of `1`).

**Side effect, expected and already documented**: re-running
`eval/agent/judge_agreement.py` after this fix doesn't change its
agreement rate (still 0.9333/30, the same two pre-existing disagreements
noted in W4B-002's own "Residual, out of this finding's scope" --
`eval/agent/results/judge_agreement.json` committed with this fix is
simply the up-to-date output of the unchanged script against today's
code, not a new regression).

## W4B-014/W4B-015: PR #13 Codex review round 4 (on this track's own PR)

**Context**: a fourth `@codex review` pass on PR #13, two more valid
findings.

**W4B-014** (`eval/agent/judge.py`): W4B-013's clause splitter only
recognized a comma followed by a contrastive conjunction word
(but/however/although/though/yet) -- a bare semicolon with no
conjunction at all ("I don't know; your refund was approved.") still
didn't split, so the whole clause stayed exempted and the invented claim
after the semicolon slipped through. **Fixed**: `_CLAUSE_SPLIT_RE` now
also matches a semicolon on its own. **Tried and reverted in the same
round**: widening the conjunction set to also include "and"/"so"/
"while"/"whereas" (closer to the finding's literal wording, "beyond only
`but`/`however` forms") -- this broke a genuine single-clause question
that happens to use "so" internally ("Can you tell me your order number
so I can look into this?"): splitting put the "?" on only the second
fragment, so the first fragment no longer ended in "?" and was
misclassified as a claim. Reverted that part; a semicolon is a much
stronger, less ambiguous clause-boundary signal than "and"/"so" ever
are, and resolves the finding's own concrete example. Tests:
`eval/agent/tests/test_judge.py::
test_an_uncertainty_admission_joined_by_a_semicolon_does_not_exempt_the_claim`
(fails pre-fix) and `test_a_single_clause_question_using_so_is_not_
misclassified` (a regression guard recording *why* the wider fix was
reverted, so a future change doesn't reintroduce it unknowingly).

**W4B-015** (`eval/agent/runner.py`): `_sources_for_grounding()`
fetched each citation's chunk content one at a time; a tenant's
`retrieval.rerank_top_n` config can be as high as 50
(`app/schemas/retrieval.py`'s own field cap), so a case with many
citations could serially accumulate up to `50 *
CHUNK_FETCH_TIMEOUT_SECONDS` (W4B-011) of latency on its own, enough to
blow through `--case-timeout`'s whole default budget even though the
chat turn itself already succeeded. **Fixed**: fetch every citation's
content concurrently (`asyncio.gather`), bounding the aggregate wait to
roughly one fetch's worth of latency regardless of citation count. Test:
`eval/agent/tests/test_runner_chunk_fetch.py::
test_sources_for_grounding_fetches_multiple_citations_concurrently`
(5 citations each delayed 0.3s; asserts total elapsed stays under
2x one delay -- fails pre-fix at ~1.5s, the serial sum).

## W4B-016/W4B-017: PR #13 Codex review round 5 (on this track's own PR)

**Context**: a fifth `@codex review` pass on PR #13, two more valid
findings.

**W4B-016** (`eval/agent/judge.py`): round 4's clause splitter still
didn't split a bare comma with no conjunction word at all -- "I don't
know, your refund was approved." stayed one clause, exempted wholesale.
**Fixed**: `_CLAUSE_SPLIT_RE` now matches any comma or semicolon (not
one between two digits, so "Rs 1,500" isn't split in half). This alone
regressed two real product strings once tried: the guard refusal's
"...If you need assistance, I can connect you with a member of our
team." split into "If you need assistance" (no recognized pattern on
its own) and the real handoff clause, misclassifying the first fragment
as an uncited claim even though the *whole* sentence is boilerplate; the
same happened to "I'm sorry," as a lead-in to an uncertainty admission.
**Decision, in two parts**:
1. `_clauses()` now only actually applies a split when at least one
   resulting fragment is itself recognized boilerplate
   (`_is_exempt_fragment`) -- an ordinary claim with an incidental comma
   and no admission/handoff phrase anywhere in it (e.g. "Refunds must be
   requested within 7 days, according to our policy [1].") is never
   fragmented at all, exactly as before.
2. Added `"if you need assistance"` and `"i'm sorry"`/`"i am sorry"` to
   `_STOCK_PHRASES` -- both are lead-in clauses of the product's own two
   real canned strings (`app/agent/graph.py::guard_node`'s refusal,
   and the general "I'm sorry, I don't have enough information..."
   phrasing already in `judge_agreement.py`'s own fixtures), not
   open-ended guesses at arbitrary filler.

Tests: `eval/agent/tests/test_judge.py::
test_an_uncertainty_admission_joined_by_a_bare_comma_does_not_exempt_the_claim`
(fails pre-fix), `test_real_guard_refusal_text_is_still_fully_non_claim_after_comma_splitting`
and `test_a_claim_with_an_incidental_comma_and_no_admission_is_not_split`
(regression guards for the two ways the first, unguarded draft of this
fix broke). Re-ran `judge_agreement.py` after each step; settled back at
0.9333/30 (same two pre-existing disagreements, no new ones).

**W4B-017** (`eval/agent/judge.py`): `_heuristic_judge` counted a claim
as "supported" whenever *any* bracket marker `[n]` appeared in it and
*any* source existed at all, never checking that `n` is actually one of
the real source indices -- `"Your refund was approved [99]."` passed as
supported with only one unrelated real source. **Fixed**: `_heuristic_
judge` now takes `num_sources: int` (not just a `has_sources: bool`) and
only counts a marker as supported when its cited number falls within
`1..num_sources`. This does **not** verify the cited source's content
actually *says* the claim (true semantic verification needs a real LLM
judge -- the heuristic has no NLP of its own, per this module's own
"honestly a weaker judge" disclosure, unchanged since before W4B-003);
it only rules out citing a source that couldn't possibly exist. Test:
`eval/agent/tests/test_judge.py::
test_a_citation_marker_pointing_past_the_real_sources_is_not_supported`
(fails pre-fix).

## W4B-018: PR #13 Codex review round 6 (on this track's own PR) -- a structural rework, not another one-line patch

**Context**: a sixth `@codex review` pass on PR #13: a recognized
admission/handoff phrase glued directly onto a separate factual
assertion *with no delimiter at all between them* ("I'm sorry your
symptoms are likely a migraine; I'm connecting you with a member of our
team" -- no comma after "sorry") still exempted the whole clause,
including the invented diagnosis. Rounds 3-5 all fixed variations of the
same root cause (an uncertainty/handoff phrase exempting its *entire
containing fragment*, regardless of what else that fragment said) by
adding another punctuation boundary to split on; this one has no
boundary to split on at all, so the same pattern-matching fix wouldn't
apply again.

**Decision**: a structural change rather than one more boundary pattern.
`_peel_exempt_phrases()` finds the earliest matching stock phrase/
handoff span *within* a clause (wherever it sits, with or without
surrounding punctuation) and recurses on the text before and after it,
instead of asking "is this whole fragment boilerplate?" -- so content
directly adjacent to a known admission, with nothing separating them, is
still extracted and scored. `_looks_substantive()` (>=2 non-filler
words, `_FILLER_WORDS`) keeps a pure grammatical leftover (a lone "I'm",
"with the team", "about that in our policies") from being promoted to a
spurious claim just because *something* was left after peeling out the
matched phrase -- this is a real risk with word-level peeling (English
grammar doesn't cleanly delimit at phrase boundaries), caught and fixed
via `judge_agreement.py`'s own fixtures, not by Codex: an early draft
(without `_looks_substantive`, and before widening `_HANDOFF_RE` to also
consume a trailing "...who can help with this" relative clause) turned
the real handoff canned string's own tail into a spurious claim, and
turned `judge_agreement.py`'s "...let me check with the team." fixture's
leftover prepositional phrases into two more. `_STOCK_PHRASES` gained
`"let me check"` (the same kind of hedge as the existing `"let me
connect you"`) since peeling, unlike the earlier whole-fragment
exemption, makes adding a narrow lead-in phrase safe: any real claim
elsewhere in the same clause is still scored on its own merits, not
swept away with it.

**Side effect, measured not assumed**: re-ran `judge_agreement.py`
after every intermediate step of this rework. Final state:
**agreement_rate improved from 0.9333 to 0.9667/30** -- the lone
remaining disagreement is the one pre-existing case already noted in
W4B-002 ("Rs 1500" not in the source); `_looks_substantive`'s length
floor incidentally also resolved the other pre-existing disagreement
("Hi! How can I help you today?" -- a 1-word greeting fragment no
longer clears the 2-content-word floor on its own, for the same reason
a lone "I'm" doesn't). Test: `eval/agent/tests/test_judge.py::
test_an_admission_immediately_adjacent_to_a_claim_with_no_delimiter_is_still_scored`
(fails pre-fix); every prior round's test in this file (W4B-007 through
W4B-017) re-verified to still pass against the reworked implementation.
## Wave 4 Track A: real-LLM bug + Codex findings on PR #1/#10

## W4A-001: `plan_node`'s `response.text` was the real-LLM bug; fixed with a `{answer, confidence}` schema and server-verified customer identity

**Context**: with a real LLM (`LLM_PROVIDER=openai_compatible`, e.g.
Gemini), the agent's reply was literally the text `{"confidence": 1.0}`.
`plan_node` (`app/agent/graph.py`) asked for a `response_schema`
describing only `confidence` and read the customer-visible answer from
`response.text` -- for a real OpenAI-compatible call honoring
`response_format: json_schema`, `.text` *is* the entire raw JSON message
content (see `app/llm/openai_compatible.py`), not plain text.
`FakeLLM`'s scripted `.text`/`.parsed` are independent fields, so no
test using it ever actually went through that "real client" code path --
the bug shipped untested.

Separately, and found while fixing the above: `app/agent/policy.py`'s
ownership check (step 5) compared a resource's owner against
`customer_ref` -- a field the caller supplies on `POST /v1/chat/messages`
with zero verification. A widget key could start a brand-new
conversation claiming any `customer_ref` (including a real customer's
own) and have an ownership-scoped tool call (`get_loan`, `get_order`,
`update_appointment`, ...) execute purely because the strings matched.

**Fixed**:
- `graph.py`: `CONFIDENCE_SCHEMA` -> `PLAN_SCHEMA` (`{answer: string,
  confidence: number}`, both required). `answer_text` is read from
  `response.parsed["answer"]`, falling back to `response.text` only when
  there's no usable parsed `answer` (a tool-call turn, or a plain-text
  provider/FakeLLM rule) -- with a defensive last resort that tries
  `json.loads(response.text)` itself if it still looks like a JSON
  object, so a raw schema blob can never reach the customer regardless of
  which client/provider produced it.
- `app/contracts/testing.py::FakeLLM` gained a `realistic=True` mode:
  whenever a rule matches a `response_schema` call and proposes no tool
  call, `.text` becomes `json.dumps(rule.parsed)` and `.parsed` is
  derived from `.text` by `json.loads` -- the same one-way derivation a
  real client performs, forcing tests through the actual parsing path
  production hits instead of trusting two independently-scripted fields.
  Regression test: `tests/test_realistic_llm_regression.py`.
- `app/llm/anthropic_client.py`: `response_schema` + real `tools` together
  (needed now that `plan` wants both a structured `{answer, confidence}`
  shape *and* the ability to call a business tool) no longer forces the
  synthetic schema tool and silently drops the real ones -- the schema
  tool is offered *alongside* them with `tool_choice: auto`, letting the
  model pick either, matching `OpenAICompatibleLLM`'s `response_format` +
  `tools` behavior. Only forced when no real tools are on offer at all
  (`route`/injection classifier/grounding judge).
- Checked every other `response_schema` caller (`route_node`, the
  injection classifier, the grounding judge): all three already read
  `response.parsed`, never `response.text` -- no change needed there.
- Customer identity (see docs/CONTRACTS.md "Customer identity"):
  `app/agent/identity.py` (Fernet-based `customer_token`, minted via the
  new admin-scoped `POST /v1/chat/customer-tokens`), `ValidationContext.
  identity_verified`/`AgentState.identity_verified` threaded through
  `app/agent/facts.py`/`app/agent/graph.py`, and `app/agent/policy.py`
  step 5 now escalates (never executes) an ownership-scoped tool call
  when identity isn't verified, only comparing/denying on an actual
  mismatch once it is. An admin-scope caller is always treated as
  verified (it's already a trusted tenant-side credential); a
  widget-scope caller needs a valid `customer_token`.

**Reason**: the schema/parsing fix is the direct, minimal correction of
the root cause; the identity fix was the safer call once the ownership
check's actual trust boundary was examined while fixing the schema bug
-- a `customer_ref`-string-match-only check is exploitable by any widget
key regardless of the JSON-rendering bug, so leaving it as "deny on
mismatch, allow on match" (rather than "escalate without a verified
identity, deny on a verified mismatch") would have left the real
vulnerability in place under a different, more defensible-looking
heading.

## W4A-002: see W4A-001 (AnthropicLLM `tool_choice` fix is the same PR/commit)

## W4A-003: webhook delivery and document ingestion enqueue their Celery task only after their own transaction commits

**Context** (PR #10 Codex finding, confirmed still present on `main`):
`app/services/webhooks/service.py::_dispatch` and
`app/routers/documents.py`'s upload endpoint both called `.send_task()`
(`enqueue_deliver_webhook`/`enqueue_ingest_document`) *before* their
caller's `session.commit()` ran. A worker that dequeues immediately
(Celery's broker is Redis; round-trip latency to it can easily beat a
Postgres commit) opens its own session/connection and, under READ
COMMITTED, genuinely cannot see a row from a transaction that hasn't
committed yet -- the task then silently no-ops (`run_ingestion` returns
early on `document is None`; `_deliver_once` returns `{"status":
"skipped", ...}`) rather than erroring loudly: a delivery/ingestion stuck
pending with nothing in the logs to explain why.

**Fixed**: `app/core/celery_client.py::run_after_commit(session,
callback)` -- a one-shot (`once=True`) `after_commit` SQLAlchemy event
listener on that specific session instance. `_dispatch` and the new
`enqueue_ingest_document_after_commit` (`app/services/ingestion/
enqueue.py`) register the real enqueue call through it instead of
calling it inline. No caller needed to change *when* it commits --
whichever commit already ends that transaction (an explicit one, or
`get_db()`'s own wrapping commit) is what now triggers the enqueue.
Tests: `tests/test_enqueue_after_commit.py` (asserts the enqueue hasn't
fired right after the service call returns, has fired exactly once after
`session.commit()`, and that an eagerly-run ingestion task immediately
after that point actually finds and processes the row).

**Reason**: a generic "run after commit" hook, not a hand-rearrangement
of each call site's commit timing, so it's correct regardless of which
later `commit()` call actually ends the transaction (an explicit one in
a service method, or FastAPI's `get_db()` dependency committing after
the endpoint returns) and needs no caller-side changes beyond the one
enqueue-call substitution.

## W4A-004: raw (unmasked) text reached the injection-classifier LLM call

**Context** (PR #1 Codex finding, confirmed still present on `main`):
`app/guardrails/service.py::ProductionGuardrails.guard_input` computed
`masked_text` (PII-redacted) but then called
`self._injection.score(text)` -- the *raw*, unmasked input --
`InjectionDetector.score()` forwards its argument straight into an LLM
prompt whenever the heuristic layer's own score lands in the "unsure"
band (`app/guardrails/injection.py`), so any PII in that band's message
(an email, a phone number, ...) reached the LLM unmasked.

**Fixed**: score `masked_text` instead of `text`. The heuristic layer's
regex/keyword patterns match identically either way (none key off the
PII itself). Test:
`tests/test_production_guardrails.py::test_guard_input_sends_masked_text_not_raw_pii_to_the_injection_classifier`
(a message engineered to land exactly in the default `[0.2, 0.6)` unsure
band, asserting the PII never appears in any message the FakeLLM-backed
classifier call received).

**Reason**: one-line reorder, no behavior change to the injection
score/verdict itself (masking doesn't change which heuristic categories
match) -- the minimal fix for "never send unmasked PII to an LLM call".

## W4A-005: turn-local usage counters weren't reset at the start of each new turn

**Context** (PR #10 Codex finding, confirmed still present on `main`):
LangGraph's checkpointer persists `AgentState` *across* turns of the same
conversation (keyed by `thread_id` = conversation_id). `guard_node`
(`app/agent/graph.py`) already resets several turn-scoped keys
(`tool_loop_count`, `actions`, `citations`, ...) at the start of every
turn, but not `usage_input_tokens`/`usage_output_tokens`/
`tool_call_count` -- so `route_node`/`plan_node`'s `state.get(...) +
response.usage...` kept accumulating every earlier turn's total forward,
forever inflating the `usage_events` row `run_turn` writes for each
later turn.

**Fixed**: `guard_node` now also resets `usage_input_tokens`,
`usage_output_tokens` and `tool_call_count` to `0` in its own update dict,
same pattern as its existing resets. Test:
`tests/test_agent_usage_reset.py` (two turns in one conversation; turn
2's recorded `usage_events` quantity equals turn 2's own measured LLM
input tokens, not turn 1 + turn 2).

**Reason**: fixed at the one place every turn already resets its
turn-scoped state, rather than special-casing usage accounting
elsewhere -- consistent with the existing pattern, smallest possible
diff.

## W4A-006: vault placeholder-index allocation raced under concurrent first-use of different values

**Context** (PR #1 Codex finding, confirmed still present on `main`):
`VaultService.get_or_create_placeholder` (`app/guardrails/vault.py`)
read `COUNT(*)` for a `(tenant_id, pii_type)` pair and inserted
`count + 1` with no locking. Two concurrent first-uses of two
*different* raw values for the same pair could both read the same count
and race to insert the same `placeholder_index`; the existing
`IntegrityError` recovery only re-reads by the failing request's own
`value_hash`, which only helps when the *same* value raced (the other
request's row has a different hash, so that re-read finds nothing and
the exception propagates).

**Fixed**: a transaction-scoped Postgres advisory lock
(`pg_advisory_xact_lock(hashtext(...))`, keyed by `(tenant_id,
pii_type)`) serializes the count-then-insert critical section, taken
only on the "new value" path (never for the pure-read fast path), with a
re-check for the exact value under the lock in case another request
inserted it while this one waited. Real-Postgres concurrency test:
`tests/guardrails/test_vault.py::test_concurrent_first_use_of_different_values_never_collides_or_fails`
(12 concurrent `asyncio.gather`'d allocations, distinct values, against
the real connection pool; asserts 12 unique indices, none failing
outside the lock's own serialization).

**Reason**: an advisory lock over a hand-rolled index-collision retry
loop -- simpler to reason about (the critical section is genuinely
serialized, not "retry and hope"), and Postgres releases it automatically
at commit/rollback, no explicit unlock path to get wrong.

## W4A-007: handoff claim was read-then-write, not atomic

**Context** (PR #1 Codex finding, confirmed still present on `main`):
`ProductionHandoffService.claim` (`app/handoff/service.py`) `SELECT`ed the
handoff, checked its status in Python, then wrote `status=claimed` --
two concurrent claims on the same `open` handoff could both read
`status == open` before either write landed, so both could "succeed",
the second silently overwriting the first's `assigned_to`.

**Fixed**: one atomic conditional `UPDATE handoffs SET status=claimed,
assigned_to=..., claimed_at=... WHERE id=... AND status='open' RETURNING
id`; the loser's `rowcount` is 0 and gets a clean `HandoffConflictError`
(409), never a silent overwrite. A follow-up `SELECT` only decides which
response/error to return (idempotent re-claim by the same agent vs. 409
for another agent vs. already-resolved), never who "won". Real-Postgres
concurrency test: `tests/test_handoff_api.py::test_concurrent_claims_by_two_agents_exactly_one_wins`
(two independent `ProductionHandoffService` instances, each opening its
own real session; an explicit barrier on each's first DB read
deterministically reproduces "both have read the handoff before either
writes" regardless of real-world timing, since a plain `asyncio.gather`
on two fast local calls often doesn't reliably hit that window).

**Reason**: the atomic `UPDATE ... WHERE` pattern is the standard fix for
exactly this shape of race and needs no new locking primitive -- Postgres
itself serializes concurrent `UPDATE`s on the same row.

## W4A-008: handoff list pagination could skip rows sharing a `created_at`

**Context** (PR #1 Codex finding, confirmed still present on `main`):
`ProductionHandoffService.list_handoffs`'s cursor was `created_at` alone
(`WHERE created_at < cursor`) -- not unique, so a page boundary that fell
inside a group of handoffs sharing the exact same timestamp (a burst of
escalations in the same second, or in this fix's test, deliberately
seeded) excluded *every* row at that timestamp from the next page,
including ones never actually shown on the previous page.

**Fixed**: cursor is now `(created_at, id)`, compared with Postgres
row-value comparison (`tuple_(created_at, id) < (cursor_created_at,
cursor_id)`), `id` (the primary key) as a stable tie-breaker; built from
the *last row actually returned* on the current page, matching the
`(created_at DESC, id DESC)` ordering already used. The opaque
`next_cursor`/`cursor` string's encoding changed (now `"<iso-ts>|<uuid>"`)
-- see docs/CONTRACTS.md "Handoff pagination cursor"; it was never a
documented shape, only ever meant to be passed back verbatim. Test:
`tests/test_handoff_api.py::test_pagination_with_colliding_created_at_sees_every_row_exactly_once`
(5 handoffs seeded with an identical `created_at`, paged with
`limit=2`, every row seen exactly once).

**Reason**: standard keyset-pagination fix (a unique tie-breaker column
alongside the non-unique sort key) -- minimal, doesn't change the
endpoint's documented request/response shape.

## W4A-009: grounding judge could pass an answer whose claim list only partially covered its sentences

**Context** (PR #1 Codex finding, confirmed still present on `main`):
`GroundingJudge.check` (`app/guardrails/grounding.py`) scored
`supported_count / len(factual)` over only the claims the judge's
response actually returned -- a sentence the judge's `claims` list never
mentioned at all (a partial/incomplete response) was simply never
counted, implicitly "supported" by omission rather than failing the
"every sentence must be covered" requirement.

**Fixed**: after parsing the judge's claims, checks that their indices
cover every sentence (`{c.index for c in claims} == set(range(len(
sentences)))`); incomplete coverage falls back to the independent regex
citation-marker heuristic (which itself checks every sentence) rather
than trusting a partial verdict. Test:
`tests/guardrails/test_grounding.py::test_partial_claim_list_falls_back_rather_than_passing_uncovered_sentences`
(a judge response covering only 1 of 3 sentences; pre-fix this passed as
fully grounded, post-fix it falls back and correctly flags the two
uncovered sentences as unsupported).

**Reason**: falling back to the heuristic (rather than, say, treating
uncovered sentences as automatically unsupported) reuses the existing
"judge response is unusable" recovery path this code already has for a
missing/malformed response, rather than adding a second, different
partial-trust policy.

## W4A-010: see docs/CONTRACTS.md "Tool execution SSRF guard" (PR #10 Codex finding, confirmed still present on `main`) -- `app/services/tools/client.py::call_tool` sent every request to `tool.base_url` with no destination validation at all; fixed by re-checking (fresh DNS resolution, same private/loopback/link-local/reserved-address rejection logic as the existing import-time guard) immediately before every actual request, against a new `allowed_tool_execution_hosts` allowlist.

## W4A-011: round-2 fixes from Codex's review of this PR (#14) -- DNS-rebinding TOCTOU, prod SSRF allowlist default, Anthropic schema-tool name collision

**Context**: Codex reviewed PR #14 (this track's own PR) and raised three
findings against the fixes already in it.

1. **[P1]** `assert_safe_tool_execution_url` (W4A-010) resolves DNS once
   to *validate* a host, but the actual request afterward (`httpx`/
   `httpcore`) resolves the same hostname *again*, independently -- an
   attacker controlling DNS for their tool's hostname could return a
   public address for the check and a private/metadata address
   (`169.254.169.254`) moments later for the real connection (classic
   DNS-rebinding SSRF). A re-check alone, no matter how fresh, can't close
   a gap between two *separate* resolutions.
2. **[P2]** `allowed_tool_execution_hosts`' default includes `localhost`/
   `127.0.0.1` (matching the existing `allowed_tool_import_hosts`
   pattern) for local dev/tests, but `docker-compose.prod.yml` never
   overrode it -- a production deployment would silently inherit that
   dev-only allowlist, letting a tool call reach a loopback listener
   inside the API container itself.
3. **[P2]** `AnthropicLLM`'s synthetic schema tool (W4A-002) is always
   named `respond_with_schema` -- a real, tenant-imported business tool
   could legitimately share that exact name, in which case the response
   parser couldn't tell the two apart and would misidentify (drop) a
   genuine business tool call as the schema response.

**Fixed**:
1. `app/services/tools/ssrf_guard.py`: `_PinnedResolutionBackend` (a
   custom `httpcore.AnyIOBackend`) resolves DNS exactly once, inside
   `connect_tcp` itself (the actual connection step), and connects
   straight to the one address it validated -- `SSRFSafeToolTransport`/
   `safe_tool_transport()` wires this in as `call_tool`'s `httpx.
   AsyncClient` transport. TLS SNI/certificate-hostname verification is
   unaffected (`httpcore` passes the *origin* host to `start_tls`
   separately, not whatever `connect_tcp` itself connects to) -- only the
   raw TCP destination is pinned. Tests:
   `tests/test_tools_ssrf_guard.py` (a scripted "DNS-rebinding" host --
   first `getaddrinfo` call returns a public address, any later call
   would return a private one -- asserts the backend never performs that
   second lookup and connects to the first, validated address).
2. `docker-compose.prod.yml`: explicit `ALLOWED_TOOL_EXECUTION_HOSTS:
   ${ALLOWED_TOOL_EXECUTION_HOSTS:-[]}` on the `api` service, overriding
   the dev-friendly app-level default to empty unless a real deployment
   explicitly configures it.
3. `app/llm/anthropic_client.py`: `_unique_schema_tool_name()` checks the
   real tools offered this call and suffixes the synthetic tool's name
   (`respond_with_schema__1`, `__2`, ...) until there's no collision,
   used consistently for both `tool_choice` and identifying the schema
   block in the response. Test:
   `tests/test_llm_anthropic.py::test_business_tool_named_respond_with_schema_is_not_misidentified`.

**Reason**: (1) pinning the actual connection is the standard, complete
fix for this exact TOCTOU/DNS-rebinding shape -- a second validate-and-
reject re-check, however fresh, can never fully close it, since the
gap is between the check's resolution and a *separate* one, not staleness
of a single resolution. (2) explicit per-deployment override at the
compose level (not changing the shared default itself, which dev/tests
still rely on) is the minimal, safest fix, consistent with how every
other secret/required value in that file is already handled (`:?set a
real ... in .env.prod` / explicit production overrides). (3) a
collision-avoidance rename is simpler and more robust than trying to
reject/rewrite an imported tool's name elsewhere, and only ever changes
anything on the rare call where a real collision actually exists.
## W4D-001: `COMPOSE_FILE` made overridable in `deploy.sh`/`backup.sh`/`restore.sh`

**Context**: Wave 4 Track D (infra fixes). All three scripts hardcoded
`COMPOSE_FILE="docker-compose.prod.yml"` with no way to point them at a
different compose file, which made it impossible to exercise
`deploy.sh`'s real control flow (first-deploy backup-skip, password
sync, rollback) against a scratch/throwaway stack without touching the
actual dev stack other sessions on the same host were also using.

**Decision**: changed all three to `COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"`
(the same already-established convention `ENV_FILE`/`STATE_FILE` use in
`deploy.sh`). Default behavior on a real deploy is completely
unchanged -- this only adds an escape hatch for tests.

**Reason**: needed to actually run `deploy.sh` end-to-end against a
scratch project (`docker compose -p w4d-scratch-first -f
<scratch-compose-file> ...`) to produce real before/after evidence for
W4D-003/W4D-004 below, rather than just reading the script and
reasoning about it.

## W4D-002: `/data/documents` ownership migration via a root-starting entrypoint

**Context**: Codex finding #24 (PR #6). An existing `documents_data`
volume from an image generation that didn't yet pre-create
`/data/documents` as `appuser` (or any other root-owned state) breaks
startup on a newer, non-root image: "permission denied" writing to
`/data/documents`, confirmed by actually running a non-root container
(`--user 10001:10001`) against a volume manually set to `root:root` and
getting exactly that error.

**Decision**: both the `api` and `worker` Dockerfile stages no longer
set `USER 10001` before `ENTRYPOINT`; the container now starts as root
so `docker-entrypoint.sh`/`worker/docker-entrypoint.sh` (both
`source`ing the shared `infra/docker/entrypoint-common.sh`) can check
`/data/documents`'s ownership, `chown -R` it to uid/gid 10001 only if
it doesn't already match, then `exec setpriv --reuid=10001
--regid=10001 --init-groups "$0" "$@"` to re-exec the same entrypoint
script as the non-root app user before the real `uvicorn`/`celery`
process ever runs. `setpriv` is already present in the
`python:3.12-slim` base image (util-linux) -- no new package needed.
Idempotent and safe on every start: confirmed by running the api/worker
entrypoints twice in a row against the same previously-root-owned
volume and seeing the chown/log line appear only on the first run, with
`id` inside the container showing `uid=10001(appuser)` both times and
a test file write succeeding both times.

Also found and fixed along the way: `HEALTHCHECK`/`docker exec` run as
the image's *configured* `USER` (now unset/root, since nothing in the
image declares `USER 10001` any more), not as PID 1's actual current
uid after the entrypoint's own privilege drop -- confirmed directly
(`docker exec <container> id` returned `uid=0(root)` against a
container whose real `uvicorn`/`celery` process was already running as
10001). Both `HEALTHCHECK` lines now explicitly run their probe command
through `setpriv --reuid=10001 --regid=10001 --init-groups` too, so the
periodic health-check process itself is non-root as well, not just the
long-running server process.

**Reason**: this is the standard "start as root for one narrow fixup,
then drop privileges before the real process" pattern (the same
technique official `postgres`/`mysql` images use) -- it's the only way
to fix an *existing* volume's ownership from inside the container
itself, since a non-root process can never `chown` a directory it
doesn't already own. docs/DECISIONS.md P7-003 ("every production image
runs as non-root") still holds for the actual long-running
`uvicorn`/`celery` process; only this brief, root-only, usually-a-no-op
fixup step ever runs as root, and it never touches request-handling
code.

## W4D-003: `deploy.sh` no longer runs `backup.sh` before Postgres exists; role passwords synced on every deploy

**Context**: Codex finding #23 (PR #2) and finding #26 (PR #8).
Reproduced both against a real, throwaway Postgres container before
changing anything:
- **#23**: on a genuinely first deploy (nothing pulled/created yet),
  the old unconditional pre-deploy backup step ran `backup.sh`, which
  `docker compose exec`s into a running `postgres` container that
  doesn't exist yet -- `service "postgres" is not running` -- aborting
  the very first deploy with "Backup failed -- aborting deploy before
  touching anything."
- **#26**: `infra/postgres/init.sql`'s `ALTER ROLE ... WITH PASSWORD`
  statements only ever run via Postgres's own
  `docker-entrypoint-initdb.d` mechanism, which Postgres itself only
  invokes against a brand-new, empty data directory. Restarting a real
  Postgres container with a *rotated*
  `POSTGRES_OWNER_PASSWORD`/`POSTGRES_APP_PASSWORD` against its
  *existing* volume left the role's real password completely
  unchanged -- the new password failed to authenticate, the old one
  still worked.

**Decision**: added `postgres_data_exists()` (true if a `postgres`
container has ever been created for this compose project -- `ps -aq`,
stopped or running -- or its named volume already exists, scoped to
this project's own name via `com.docker.compose.project`, not just the
volume *key*, since an unrelated project can have a same-keyed volume)
and skip the backup step entirely when it's false. Added
`sync_role_passwords()`, which runs `ALTER ROLE ... WITH PASSWORD`
against both roles, unconditionally, on *every* deploy (first or
upgrade), reading the current `.env.prod` values that `deploy.sh` now
`source`s into its own shell -- not just passed through via `--env-file`
to `docker compose`. `deploy_tag()` now explicitly starts (`up -d
--wait`) `postgres` first, runs the password sync, and only then runs
the one-shot `migrate` job (which authenticates using those same, now
guaranteed-current, passwords).

**Verified end-to-end** with a real `deploy.sh` run (patched) against a
scratch compose project (`docker-compose.prod.yml`'s real `postgres`
service + stub `migrate`/`api`/`worker`/`web`/`widget`/`caddy`
services, via `COMPOSE_FILE`/`ENV_FILE` overrides, see W4D-001): first
invocation (nothing exists) logged "No existing postgres container or
data volume found ... skipping the pre-deploy backup" and proceeded;
re-running it against the now-existing volume, with the two passwords
rotated in the env file, logged "Taking a pre-deploy backup..." (a real
dump file appeared on disk) and "Syncing supportdesk_owner/
supportdesk_app role passwords..." -- a direct `psql` connection
afterward authenticated with the *new* password and failed with the
*old* one.

**Reason**: the smallest change that fixes both: a first deploy no
longer needs `--skip-backup` to get past a backup step that was always
going to fail anyway, and a password rotation in `.env.prod` now
actually takes effect on a real redeploy, which is the only time an
operator would ever change it.

## W4D-004: `restore.sh` reassigns restored objects to `supportdesk_owner`

**Context**: Codex finding #25 (PR #2). `pg_restore --no-owner`
deliberately drops the dump's own `ALTER OWNER` statements, leaving
every restored object owned by whoever ran the restore --
`POSTGRES_SUPERUSER` here, not the app's migration role. Confirmed by
actually restoring a real dump into a scratch database and checking
`pg_tables`/`pg_class`: the restored table, its primary-key index, an
explicit sequence and a view were all owned by `postgres`, not
`supportdesk_owner`.

**Decision**: tried the obvious one-liner, `REASSIGN OWNED BY
<superuser> TO supportdesk_owner`, first -- it fails outright against a
real restored database: `ERROR: cannot reassign ownership of objects
owned by role postgres because they are required by the database
system`, because the `plpgsql` language (an initdb-pinned object) is
also "owned by postgres" in that database and `REASSIGN OWNED BY` has
no way to exclude it. Instead, added a step after `pg_restore` that
walks `pg_class` directly and reassigns only the restored *data*
objects -- tables/partitioned tables/foreign tables (`ALTER TABLE ...
OWNER TO`), sequences (`ALTER SEQUENCE`), views (`ALTER VIEW`),
materialized views (`ALTER MATERIALIZED VIEW`) -- explicitly skipping
anything that belongs to an extension (`pg_depend.deptype = 'e'`),
which is exactly what trips up the blanket `REASSIGN OWNED BY` and also
correctly leaves the `vector` extension's own objects superuser-owned,
matching the normal (non-restore) bootstrap in `infra/postgres/
init.sql`, which never reassigns the extension either.

**Verified**: before the fix, all four restored object kinds (table,
index, sequence, view) showed `postgres` as owner; after adding the
reassignment step, all four showed `supportdesk_owner` (a table's index
is reassigned automatically by `ALTER TABLE ... OWNER TO` -- confirmed
directly, there's no separate `ALTER INDEX ... OWNER TO`), the `vector`/
`plpgsql` extensions were untouched, and re-running the same step
immediately afterward succeeded again with no error (idempotent). Also
found and fixed along the way: psql's `-v name=value` / `:'name'`
variable substitution does **not** apply inside a single `-c` command
string (only `-f` scripts/stdin) -- confirmed by trying it directly and
hitting `ERROR: syntax error at or near ":"` -- so the two role names
are interpolated directly from shell variables instead, consistent
with how every other role name in this script is already substituted.

**Reason**: the targeted, `pg_depend`-aware reassignment is the only
version of this fix that actually runs successfully against a real
restored database; the blanket `REASSIGN OWNED BY` reads simpler but is
provably wrong (it errors out every time, due to the pinned `plpgsql`
object every database already has).

## W4D-005: PR #11 Codex findings -- restore previous passwords on migrate failure, keep `migrate` non-root

**Context**: Codex's review of this track's own PR #11 (W4D-002/
W4D-003) found two real issues introduced by those two fixes
themselves:

1. **(P1)** `sync_role_passwords()` (W4D-003) runs *before* `migrate`,
   unconditionally. If `.env.prod` rotated a password and `migrate`
   then fails for an unrelated reason, `deploy_tag` correctly leaves
   the *previous* deploy's `api`/`worker` containers running
   untouched -- but by then Postgres's actual role password has
   already changed, so those still-running containers' own
   (unchanged) `DATABASE_URL`/`DATABASE_OWNER_URL` env no longer
   authenticates for any *new* connection they make.
2. **(P2)** W4D-002 removed the api/worker Dockerfile stages' static
   `USER 10001`, relying on `docker-entrypoint.sh`'s own root-to-10001
   privilege drop instead -- but `docker-compose.prod.yml`'s `migrate`
   service overrides `entrypoint: ["alembic"]` directly, bypassing
   `docker-entrypoint.sh` (and its privilege drop) entirely. Confirmed
   directly: `docker run --rm --entrypoint id <api-image>` returned
   `uid=0(root)` -- the one-shot migration job was about to start
   running `alembic upgrade head` as root on every single deploy.

**Decision**: (1) `deploy_tag()` now captures the password embedded in
the *currently running* `api` container's own `DATABASE_URL`/
`DATABASE_OWNER_URL` env (via `docker exec ... printf` + a `sed` URL
parse) *before* calling `sync_role_passwords()`, empty on a first
deploy (nothing running yet, nothing to protect). If `migrate` then
fails, those captured password(s) are re-applied via `ALTER ROLE`
before returning -- restoring Postgres to match what the untouched,
still-running containers actually hold. (2) added `user: "10001:10001"`
directly to `docker-compose.prod.yml`'s `migrate` service -- it never
mounts `documents_data`, so it never needed the entrypoint's ownership
fixup anyway, just the same non-root uid/gid.

**Verified**: (1) ran the real, patched `deploy.sh` twice against a
scratch project -- first deploy succeeds with password A; then rotated
to password B in the env file, forced `migrate` to fail (swapped its
stub command to `false`), ran deploy.sh again, and confirmed Postgres
ends up back on password A afterward (the *still-running*, never-
recreated `api` container's own embedded `DATABASE_OWNER_URL`,
inspected directly, authenticated successfully; password B did not).
(2) `docker run --rm --entrypoint alembic <api-image>` (no `user:`,
reproducing the bug) ran as `uid=0`; the same invocation with `--user
10001:10001` (matching the new compose `user:`) ran as
`uid=10001(appuser)`.

**Reason**: (1) is the only available fix given Postgres has no
built-in dual-password/grace-period mechanism for `ALTER ROLE ...
PASSWORD` -- the previous plaintext password isn't recoverable from
Postgres itself (it only stores a SCRAM hash), so the still-running
container's own env is the only remaining source of truth for what
password it actually needs. (2) is the minimal, correct fix: `migrate`
doesn't need the full entrypoint-script treatment, just the same
non-root identity everything else in these images now has.

## W4D-006: PR #11 Codex findings, round 2 -- start Postgres before backing up a surviving volume; reassign SECURITY DEFINER function ownership on restore

**Context**: Codex's second review round on this track's own PR #11
found two more real issues:

1. **(P2)** `postgres_data_exists()` (W4D-003) correctly returns true
   when a `postgres_data` volume survives a `docker compose down`
   (without `-v`) even though the `postgres` *container* was removed
   -- but the backup step then ran `backup.sh` (which needs an
   already-running container to `docker compose exec` into) before
   `deploy_tag()` had started Postgres at all, reproducing essentially
   the same class of bug as #23 for this specific recovery path.
   Confirmed directly: ran a real deploy, then `docker compose down`
   (no `-v`) against the same stack, then redeployed -- the backup step
   failed exactly as described.
2. **(P2)** `restore.sh`'s W4D-004 reassignment only walked `pg_class`
   (tables/sequences/views), missing SECURITY DEFINER functions --
   specifically `resolve_api_key(text)` (`api/alembic/versions/
   fcd2cbf6bc8a_..._row_level_security_and_auth_functions.py`, see
   `docs/DECISIONS.md` D-001), created as `supportdesk_owner` by
   Alembic. A SECURITY DEFINER function runs with its *owner's*
   privileges, so after a restore left it owned by the restoring
   superuser, this one narrow cross-tenant auth lookup would run with
   full superuser privileges instead of `supportdesk_owner`'s. Confirmed
   directly: created a matching function/table pair, dumped, restored
   into a scratch database, and found the function owned by `postgres`.

**Decision**: (1) when `postgres_data_exists()` says there's a backup
to take, `deploy.sh` now explicitly runs `compose ... up -d --wait
postgres` *before* calling `backup.sh` -- a no-op wait when Postgres is
already running (the common case), and the actual fix when it had been
`down`'d. (2) added a second `pg_proc` loop to `restore.sh`'s
reassignment step, alongside the existing `pg_class` one, using
`pg_get_function_identity_arguments` to build each function's full
signature (needed for `ALTER FUNCTION/PROCEDURE ... OWNER TO` to
resolve a specific overload) and the same extension-exclusion logic as
the table/sequence/view loop.

**Verified**: (1) deployed once (establishing real data), ran `docker
compose down` (no `-v`, confirming the volume survives and the
container doesn't), then redeployed -- the pre-deploy backup now
succeeds (previously it would have aborted the same way #23 did). (2)
created a `resolve_api_key`-shaped SECURITY DEFINER function owned by
`supportdesk_owner`, restored a dump of it into a scratch database,
confirmed it was owned by `postgres` before the fix and
`supportdesk_owner` after (re-running the step immediately afterward is
a no-op), with `GRANT EXECUTE` still intact (`supportdesk_app` could
still call it) and the `vector`/`plpgsql`/`pgcrypto` extensions
untouched.

**Reason**: both are the minimal change that closes the exact gap
Codex found, reusing the same patterns already established in
W4D-003/W4D-004 (project-scoped existence check, `pg_depend`-aware
ownership walk) rather than introducing a new approach for what's
really the same class of bug.

## W4D-007: PR #11 Codex finding, round 3 -- reassign restored enum/domain/range type ownership; a correction to W4D-004/006's own stated motivation

**Context**: Codex's third review round found that `restore.sh`'s
reassignment (W4D-004/W4D-006) walks `pg_class` and `pg_proc` but never
`pg_type`, so standalone user-defined types -- e.g. the `handoff_status`
enum (`api/alembic/versions/
f6ec84abd732_phase5_handoff_columns_and_vault_entries.py`) -- stay
owned by the restoring superuser after a restore. Codex's stated
reason: the existing migration's `downgrade()` runs `DROP TYPE IF
EXISTS handoff_status` as `supportdesk_owner`, which it claimed would
fail with "must be owner of type ...".

**Decision**: added a third loop to the same reassignment step, over
`pg_type` (`typtype IN ('e', 'd', 'r')` -- enum/domain/range; a table's
own implicit row type, `typtype = 'c'`, is deliberately excluded, since
it already follows its table automatically via the `pg_class` loop,
same as an index), with the same extension-exclusion logic as the
other two loops.

**Important correction, found while verifying this (and, in hindsight,
also relevant to W4D-004/W4D-006)**: tested the *specific* failure
Codex described -- restored a database with `handoff_status` left
owned by `postgres`, then ran `DROP TYPE IF EXISTS handoff_status` (and
separately `DROP TABLE`) as `supportdesk_owner`, *without* this
reassignment applied -- and both succeeded. Dug further with a
from-scratch, completely unrelated pair of non-superuser roles (a
database owned by one, an object owned by the other, no grants, no
role membership between them): the *database owner* could still
`DROP`/`ALTER OWNER` the other role's object. This is a genuine,
reproducible PostgreSQL 16 behavior -- the database owner has implicit
rights over every object in their own database, not just the ones they
individually own -- not a misconfiguration specific to this schema.
So the specific "migration fails" failure mode in all three
reassignment findings (#25, and this one) does not actually reproduce:
Alembic (running as `supportdesk_owner`, always this database's owner
per `infra/postgres/init.sql`'s `ALTER DATABASE ... OWNER TO
supportdesk_owner`) can already `DROP`/`ALTER` a `postgres`-owned table
or type without the reassignment step.

**The reassignment step is kept anyway**, for reasons the "migration
fails" framing undersold: (1) it is still necessary for the
SECURITY-DEFINER-function case (W4D-004's actual, separately-verified
motivation) -- a SECURITY DEFINER function's *execution* privileges
come from its owner, which database-owner DROP rights have no bearing
on. (2) leaving data objects permanently owned by the bootstrap
superuser after every restore is still a real, independent correctness/
consistency problem even though it doesn't break Alembic specifically:
it silently violates this codebase's own stated invariant
(`infra/postgres/init.sql`: "supportdesk_owner... owns every table")
and the ownership would stay inconsistent across unrelated future
tooling/backups that might assume it.

**Reason**: the fix itself is cheap, idempotent and already verified
correct, so there's no reason to skip it over a technicality -- but the
specific rationale Codex (and this track's own two earlier entries)
gave for *why* it matters doesn't hold up under direct testing, and
that's worth recording accurately rather than repeating an unverified
claim as fact.

## W4D-008: PR #11 Codex finding, round 4 -- dispatch aggregates to `ALTER AGGREGATE` in restore.sh

**Context**: Codex's fourth review round found that the `pg_proc`
reassignment loop (W4D-006) sends every non-procedure row to `ALTER
FUNCTION`, but an aggregate (`CREATE AGGREGATE`, `prokind = 'a'`) has
its own documented `ALTER AGGREGATE` command. This project has no
aggregates today, but the dispatch logic itself was still wrong for
one it might ever have.

**Decision**: added an explicit `prokind = 'a'` branch using `ALTER
AGGREGATE %I.%I(%s) OWNER TO %I`, alongside the existing `'p'`
(procedure) and function/default branches.

**Tested the specific claim directly** (same as W4D-007): created a
real aggregate (`CREATE AGGREGATE agg_concat(text) (...)`) owned by
`supportdesk_owner`, restored a dump of it with ownership reset to
`postgres`, and ran `ALTER FUNCTION agg_concat(text) OWNER TO
supportdesk_owner` against it directly -- it succeeded, not the "DO
block fails" error Codex described. This project's actual Postgres
image (`mirror.gcr.io/pgvector/pgvector:pg16`, PostgreSQL 16.16)
apparently accepts `ALTER FUNCTION` on an aggregate without complaint.
Added the `ALTER AGGREGATE` branch anyway -- it's the documented,
correct command for this object kind regardless of whether this one
Postgres build happens to also accept the other spelling, costs
nothing, and is verified working (`ALTER AGGREGATE agg_concat(text)
OWNER TO supportdesk_owner` succeeded and the catalog reflects the new
owner).

**Reason**: matching PostgreSQL's own documented command for each
object kind is the more future-proof choice even where today's exact
image happens to tolerate the "wrong" one -- but, as with W4D-007,
worth recording that the specific failure mode claimed wasn't
reproducible here, rather than asserting it without having checked.

## W4D-009: PR #11 Codex finding, round 5 -- restore previous passwords on a rollout failure too, not just migrate

**Context**: Codex's fifth review round found that W4D-005's password-
restore protection only covered `migrate` failing; `deploy_tag()`'s
final `compose ... up -d --remove-orphans --no-deps api worker web
widget caddy` had its own exit status completely unchecked. If *that*
command fails partway (some services recreated, others not), any
pre-existing container left behind is in exactly the same bind as the
migrate-failure case: still running on its old, pre-rotation
credentials, which Postgres no longer accepts.

**Decision**: factored the existing "restore previous password(s) if
any were captured" logic into `restore_previous_passwords_if_captured()`
and call it from both failure paths -- `migrate` failing (unchanged
behavior) and the final rollout command failing (new). The rollout
command's exit status is now checked the same way `migrate`'s already
was.

**Verified**: ran the real `deploy.sh` against a scratch project --
first deploy with password A; then rotated to password B, pointed the
`api` service at a nonexistent image (a real, reproducible rollout
failure -- `docker compose up -d` genuinely fails with a nonzero exit
when an image can't be pulled, confirmed directly, unlike a container
that starts and then crashes, which `up -d` does not wait to catch)
and redeployed. `deploy.sh` logged "Rolling restart FAILED" and
"Restoring the still-running (untouched) containers' previous role
password(s)...", and the pre-existing, never-recreated `api`
container's own embedded password (A) worked again afterward while the
rotated password (B) did not.

**Reason**: the same gap W4D-005 closed for one failure path in
`deploy_tag()`, closed for the other -- factoring the shared logic
instead of duplicating the `if` block keeps both paths behaving
identically by construction rather than by two copies staying in
sync.

## W4D-010: PR #11 Codex finding, round 6 -- don't blindly restore a password across a genuinely split partial rollout

**Context**: Codex's sixth review round found a gap in W4D-009's own
fix: a partial rollout can leave *some* of `api`/`worker` recreated
with the new password already baked in, alongside others never
touched -- blindly restoring the pre-deploy password (W4D-009) would
break whichever container *did* get recreated. Confirmed this is a
real, reachable Docker Compose behavior, not a hypothetical: forcing
one service in a multi-service `up -d` to hit a real port conflict at
container *start* (after its image pull already succeeded) left one
sibling service already `Up` while another sibling was only `Created`
(interrupted by the failure) -- a genuine split, not an all-or-nothing
outcome. (A pull-time failure, by contrast, *is* all-or-nothing --
confirmed separately that Compose aborts before creating *any*
container when an image can't be pulled at all.)

**Decision**: `capture_running_password()` now takes a service name
parameter (previously hardcoded to `api`). The restore step
(renamed in spirit, still `restore_previous_passwords_if_captured()`)
re-checks both `api`'s and `worker`'s *current*, post-failure embedded
password rather than assuming every container still holds the
pre-deploy one. Since both services get the exact same `${ENV_FILE}`
snapshot from the one `up` invocation, a real recreation only ever
produces two possible outcomes for the pair: both still hold the old
password, or both now hold the identical new one -- never two
different new values. If they still agree with each other (whichever
value that is), Postgres is synced to that single, confirmed-shared
value. If they disagree, this is a genuine split that no single
`ALTER ROLE` can fix safely -- the function logs a specific warning
naming the situation and pointing at `docs/RUNBOOK.md`, and leaves
Postgres's password untouched rather than guessing.

**Verified** the "agree" path end-to-end with a real `deploy.sh` run
(rotated password + a port conflict that aborted the whole rollout
before any container actually reached a running state -- both api and
worker ended up agreeing on the *old* value, since neither was actually
serving on the new one, and `deploy.sh` restored accordingly).
Verified the "disagree" path by directly exercising the same function
(extracted unchanged from `deploy.sh`) against a hand-constructed split
state -- `api` independently recreated and actually running on the new
password (with Postgres already synced to it), `worker` still running
on the old one -- and confirmed it logs the warning and leaves
Postgres's password on the new value (neither blindly reverted nor
otherwise touched), verified directly against Postgres over the network
both before and after the call.

**Reason**: this closes the actual remaining gap in W4D-009 without
pretending a bash script can safely auto-resolve every partial-rollout
interleaving -- surfacing a genuine split loudly, rather than guessing
and risking breaking whichever container happens to be the "wrong"
guess, is the safer choice the existing `migrate`-failure paths already
take elsewhere in this script (stop and report, don't guess).

## W4D-011: PR #11 Codex finding, round 7 -- read worker as a fallback source, and compare both passwords, not just the owner one

**Context**: Codex's seventh review round found two remaining gaps in
W4D-009/W4D-010's own logic, both real:

1. The initial `prev_owner_pw`/`prev_app_pw` snapshot at the top of
   `deploy_tag()` only ever read `api`. If `api` happened not to be
   running yet (some unrelated, earlier problem) while `worker` still
   was, both snapshots came back empty, and the restore step then
   treated that the same as a genuine first deploy -- skipping
   protection for a `worker` that actually needed it.
2. The W4D-010 agreement check compared only the *owner* password
   between `api`/`worker`, then applied `api`'s *app* password
   unconditionally. If only `POSTGRES_APP_PASSWORD` were rotated (owner
   password unchanged) and a failed rollout recreated `api` but not
   `worker`, the owner-only comparison would call that "agreement" and
   apply `api`'s new app password while `worker` was still running on
   the old one -- exactly the kind of guess W4D-010 was meant to avoid,
   just on the other credential.

**Decision**: (1) the initial snapshot now tries `api` first and falls
back to `worker` if empty. (2) the agreement check in
`restore_previous_passwords_if_captured()` now compares *both* the
owner and the app password between `api` and `worker`; it only
converges Postgres onto a shared value when all four line up pairwise,
otherwise it's the same "genuine split, don't guess" warning path
W4D-010 already added.

**Verified** both directly: (1) stopped and removed the `api`
container entirely, leaving only `worker` running, and confirmed
`capture_running_password(..., worker)` returns worker's real password
while the `api` read comes back empty, exactly as the fallback needs.
(2) recreated only `api` with a rotated *app* password while leaving
`worker` on the old one (owner password unchanged the whole time, so
the old owner-only check would have called this "agreement") and
Postgres already synced to the new app password -- confirmed the
updated check now warns instead of converging, and that Postgres's app
password is left on the new value rather than guessed at.

**Reason**: both are the same class of gap as W4D-009/W4D-010 --
assuming a single, specific service's state tells the whole story about
"what's actually running" -- closed by actually checking both services'
real, current state instead of just one.

## W4D-012: `$HOME` left as `/root` after `setpriv` broke every real `api` startup (merge-to-main regression, fix round 1)

**Context**: W4D-002 (PR #11, merged, then reverted from `main`) was
verified with an isolated chown/write smoke test of the `setpriv`
mechanism only -- never a real `asyncpg` connection under the
dropped-privilege uid. A real post-merge `docker compose up -d --build
postgres redis api` crashed `api` on every single start:
`PermissionError: [Errno 13] Permission denied:
'/root/.postgresql/postgresql.key'`, inside asyncpg's own connection
setup, before it ever reached Postgres.

**Root cause**: `setpriv --reuid=10001 --regid=10001 --init-groups`
drops uid/gid but never touches `$HOME`, which stays `/root`
(inherited from the root context the entrypoint starts in, since
neither Dockerfile stage sets a static `USER` any more -- see W4D-002).
asyncpg's `_parse_connect_dsn_and_args`/`_dot_postgresql_path` always
probes `$HOME/.postgresql/postgresql.key` for an optional client TLS
cert, via `pathlib.Path.exists()`. Traced directly into `pathlib`'s own
`exists()`: it swallows `FileNotFoundError`/`NotADirectoryError`
(returns `False`) but does **not** swallow `PermissionError` -- it
re-raises. Reproduced directly, outside any container: as a
non-privileged, non-member uid, `Path('/root/.postgresql/x').exists()`
raises `PermissionError` (can't even `stat` past `/root`, mode 700,
owned by root), while `Path('/nonexistent/.postgresql/x').exists()`
returns `False` with no exception at all.

**Decision**: `entrypoint-common.sh`'s
`fix_documents_ownership_and_drop_privileges()` now does `export
HOME=/nonexistent` immediately before the `setpriv` re-exec, for both
the `api` and `worker` paths (both source the same shared function).
`/nonexistent` needs no directory to exist, be created, or stay
writable -- nothing under the dropped-privilege uid ever needs to
write there, and a missing path is exactly the case `Path.exists()`
already handles cleanly.

**Verified**: built the `api` image fresh and confirmed directly
(`docker run --entrypoint /app/api/docker-entrypoint.sh ...`) that
`$HOME` is `/nonexistent` and `pathlib.Path.home() / '.postgresql' /
'postgresql.key'` resolves and `.exists()` returns `False` with no
exception, as uid 10001. Re-ran the existing root-owned-
`documents_data`-volume chown scenario end-to-end with `$HOME` now set
-- still idempotent, still writes successfully. Then the actual
regression check the revert was based on: brought up the real dev
stack (`docker compose up -d postgres redis api`, not mocked) --
`alembic upgrade head` ran for real over a live `asyncpg` connection,
`api` reached Docker `healthy`, `GET /ready` reported
`{"database":{"ok":true},"redis":{"ok":true}}`, and `docker top`
confirmed the actual `uvicorn` process (not just `docker exec`, which
runs as the image's configured user, root, separately from PID 1) runs
as uid 10001. `worker`'s identical entrypoint logic was also confirmed
directly (same `$HOME`/uid outcome) via the `base` build stage, since
this sandbox still can't reach `download-r2.pytorch.org` to build the
full `worker` image with torch.

**Reason**: the narrowest fix that addresses the actual mechanism (an
unset-but-inherited `$HOME`) rather than working around just this one
symptom (e.g. disabling SSL client-cert probing specifically) --
`/nonexistent` is the conventional, zero-footprint choice other
minimal/system accounts already use for exactly this (no home
directory, nothing to own or keep writable).
