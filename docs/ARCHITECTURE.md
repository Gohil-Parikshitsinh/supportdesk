# SupportDesk Architecture (Phase 0: Foundation)

## Overview

SupportDesk is a multi-tenant AI customer-support agent SaaS. Businesses
("tenants") upload policy documents and define tone, permitted actions,
refund limits and escalation rules in YAML. Later phases add an AI agent
that answers customers with citations and calls the tenant's backend APIs
under a policy validator. **Phase 0 builds only the foundation**: schema,
tenant isolation, auth, API contracts, a typed frontend skeleton, and the
dev/CI pipeline. No agent, retrieval, ingestion or LLM calls exist yet.

## Components

```
┌─────────────┐      ┌──────────────────────────────────────────┐
│   web/      │ REST │  api/ (FastAPI)                           │
│ React + TS  ├─────►│  routers -> services -> SQLAlchemy models │
│ (Vite, TQ)  │      │  core/auth: API key -> tenant context      │
└─────────────┘      └───────────────┬────────────────────────────┘
                                      │ asyncpg (async SQLAlchemy 2.0)
                                      ▼
                          ┌───────────────────────┐
                          │ PostgreSQL 16+pgvector │
                          │ RLS FORCED on every    │
                          │ tenant-owned table     │
                          └───────────────────────┘
                                      ▲
                                      │ tenant context via task payload
                          ┌───────────────────────┐
                          │ worker/ (Celery)       │
                          │ skeleton only: task     │
                          │ signatures + tenant ctx │
                          └───────────────────────┘
                                      ▲
                                      │
                          ┌───────────────────────┐
                          │ Redis (broker/backend) │
                          └───────────────────────┘
```

- **api/**: FastAPI app. `app/core` holds config, security (API key hashing,
  auth dependency), and the DB session/engine setup. `app/db` holds the
  declarative base and async session factory. `app/models` is one
  SQLAlchemy module per table. `app/schemas` holds Pydantic v2 request/response
  models, plus `contracts.py` for cross-service message contracts (WebSocket,
  Celery task payloads, webhook events) that are *defined but not wired up*
  in Phase 0. `app/routers` holds the implemented endpoints. `app/services`
  holds business logic kept out of routers (api key issuance, tenant admin).
- **worker/**: a minimal Celery app (`app/celery_app.py`) wired to Redis,
  with a `with_tenant_context` decorator that extracts `tenant_id` from a
  task's kwargs and applies it as DB session state identically to the API's
  request-scoped dependency. No real tasks are implemented, since
  ingestion/retrieval belong to a later phase.
- **web/**: Vite + React + TypeScript (strict). `pnpm gen:api` runs
  `openapi-typescript` against `api/openapi.json` to produce
  `web/src/api/schema.d.ts`; a small typed fetch wrapper
  (`web/src/api/client.ts`) uses those types. One page renders `/health`
  status and, given an API key, calls `/v1/me`.
- **mock-tenants/**: placeholder for Phase 1+ sample tenant fixtures
  (policy YAML, documents). Phase 0 only seeds real DB rows for three
  demo tenants via `make seed`; no mock tenant *content* is built here yet.

## Data flow (Phase 0)

1. A request arrives at FastAPI with header `Authorization: Bearer sd_live_...`
   or `sd_pub_...`.
2. The `get_current_key` dependency extracts the raw key, hashes it
   (SHA-256), and calls the `resolve_api_key(key_hash)` SQL function (see
   "Tenant isolation model" below) to get `(tenant_id, scopes, revoked_at)`
   while still running as the unprivileged `app` role, before any
   `app.tenant_id` is set.
3. If the key is unknown or revoked, the dependency raises `401`. If the
   endpoint requires a scope the key doesn't have (e.g. a widget key
   calling an admin endpoint), it raises `403`.
4. On success, the dependency runs `SET LOCAL app.tenant_id = '<uuid>'`
   inside the current transaction and attaches `tenant_id`/`scopes` to the
   request state. Every query after this point is implicitly filtered by
   PostgreSQL row-level security — the application code never needs to
   (and never should) add `WHERE tenant_id = ...` itself; RLS is the
   enforcement boundary, application filtering is defense in depth at most.
5. The router/service layer runs ordinary SQLAlchemy queries. RLS silently
   restricts all reads/writes to the caller's tenant.
6. The transaction commits (or rolls back), which also ends the `SET LOCAL`
   scope (`SET LOCAL` is transaction-scoped in Postgres).

## Tenant isolation model

- Every tenant-owned table has `tenant_id UUID NOT NULL`, plus
  `created_at`/`updated_at` timestamps, and a UUID primary key.
- `ALTER TABLE ... ENABLE ROW LEVEL SECURITY` **and** `FORCE ROW LEVEL
  SECURITY` is applied to every tenant table — `FORCE` matters because
  without it, the table owner (and any role with `BYPASSRLS`) silently
  skips RLS, which would make the guarantee worthless if a future
  migration runs as the owner role from app code.
- Policy on each table: `USING (tenant_id = current_setting('app.tenant_id')::uuid)`
  for SELECT/UPDATE/DELETE, and a matching `WITH CHECK` for
  INSERT/UPDATE, so a session can neither read another tenant's rows nor
  insert/relabel a row into another tenant.
- **Two database roles**:
  - `supportdesk_owner` — owns all tables, runs Alembic migrations, has
    normal superuser-free DDL rights, and has `BYPASSRLS` (needed only so
    the `resolve_api_key` function below can work under `FORCE ROW LEVEL
    SECURITY`; see D-001). Used only by migrations and that one function,
    never to serve a request directly.
  - `supportdesk_app` — used by the FastAPI app and Celery workers. Has
    `SELECT/INSERT/UPDATE/DELETE` grants but explicitly **no**
    `BYPASSRLS` and is not the owner of any table, so `FORCE ROW LEVEL
    SECURITY` applies to it. This is the role whose connections carry
    `SET LOCAL app.tenant_id`.
- **The bootstrap problem**: authentication must look up a row in
  `api_keys` to discover which tenant a key belongs to, but `api_keys` is
  itself RLS-protected and no `app.tenant_id` exists yet at that point in
  the request. Disabling RLS on `api_keys`, or granting the app role
  `BYPASSRLS`, would both defeat the isolation guarantee. The chosen fix
  (see `docs/DECISIONS.md` D-001) is a `SECURITY DEFINER` SQL function,
  `resolve_api_key(key_hash text)`, owned by `supportdesk_owner`, that
  looks up only `tenant_id`, `scopes`, and `revoked_at` for a given hash,
  with `EXECUTE` granted to `supportdesk_app`. It is the *only* way the
  app role can read across tenants, and it returns no data beyond what
  auth needs (no key names, no other tenants' keys).
- A platform-admin-only endpoint (`POST /v1/admin/tenants`) is the one
  place that creates a tenant with no pre-existing tenant context. It is
  protected by a separate bearer secret from env (`PLATFORM_ADMIN_TOKEN`),
  not by a tenant API key. `tenants` itself has no RLS (it isn't
  tenant-owned), so the insert is an ordinary app-role write; the handler
  then runs `SET LOCAL app.tenant_id` to the new id for the rest of the
  transaction — see D-002.

## Testing the isolation boundary

Because RLS is a database-level guarantee, Phase 0's tests run against a
real PostgreSQL container (never mocked): one test creates two tenants and
proves tenant A's key cannot read tenant B's `api_keys`/`documents`/
`conversations` rows, and a second test connects directly as
`supportdesk_app` with **no** `app.tenant_id` set and asserts every tenant
table returns zero rows (the fail-closed default).

## What Phase 0 deliberately does NOT include

- No document ingestion/chunking/embeddings pipeline (tables + `vector`
  column exist; nothing populates or queries them).
- No agent loop, retrieval, or LLM calls.
- No policy YAML parsing/validation logic beyond storing `yaml_text`/`parsed`.
- No real Celery tasks — only the app skeleton, broker wiring, and the
  `with_tenant_context` helper, proven with a trivial `ping` task.
- No built frontend screens beyond the health/me smoke-test page.

## Phase 1: Retrieval -- plan

Scope: document upload/ingestion, chunking, embeddings, hybrid retrieval
(lexical + vector + rerank), citations. Touches `api/app/**/documents*`,
`api/app/**/retrieval*`, `api/app/services/ingestion/`,
`api/app/services/retrieval/`, `worker/worker/ingestion/`,
`worker/worker/ml/`, `worker/worker/tasks.py`, `api/tests/`, `seed/docs/`,
`eval/retrieval/`. Append-only edits to shared files (`Makefile`,
`docker-compose.yml`, `README.md`, `docs/DECISIONS.md`,
`api/openapi.json`), decisions prefixed `P1-`.

**Request/data flow**

```
POST /v1/documents (multipart)
  -> documents router -> Storage.save() (local disk) -> Document row
     (status=uploaded) -> audit_log row -> enqueue Celery task
     "supportdesk.ingest_document" (IngestDocumentPayload, already
     defined in app/schemas/contracts.py)

worker: ingest_document task (with_tenant_context)
  -> status=processing
  -> parse (PyMuPDF / python-docx / BeautifulSoup / plain read)
  -> chunk by heading path, ~500 tokens, 15% overlap, sentence-safe
  -> embed chunks in batches (EmbeddingProvider)
  -> replace old chunks for this document_id, insert new ones
  -> status=ready (or failed, with a readable error; transient errors
     retried up to 3 times via Celery's bind+self.retry)

GET/POST /v1/retrieval/search (admin-scope only) and the Phase 4 agent's
future in-process call both go through api/app/services/retrieval/service.py
search():
  -> embed the query (EmbeddingProvider)
  -> lexical_search() (Postgres FTS, 'simple' config, ts_rank_cd) and
     vector_search() (pgvector HNSW, cosine) run concurrently, each on
     its own tenant-scoped session/connection (top 20 each)
  -> reciprocal_rank_fusion() (k=60) merges them into one ranked list
  -> top `top_k` fused candidates go to the Reranker; the result is
     sorted by rerank_score and the top `rerank_top_n` are returned as
     RetrievedChunk, with format_citation()/citation objects attached by
     the caller.
```

**Provider interfaces (`api/app/services/retrieval/providers.py`)**:
`EmbeddingProvider.embed(texts) -> list[list[float]]` (1024-dim, matches
`chunks.embedding vector(1024)`) and `Reranker.rerank(query, candidates)
-> list[float]`. Three implementations exist behind these interfaces:

- `FakeEmbeddingProvider` / `FakeReranker`
  (`api/app/services/retrieval/fakes.py`): deterministic, dependency-free
  (hashing-trick bag-of-words embeddings; lexical-overlap reranker
  scores). Used by every test and by local/CI runs — never downloads a
  model.
- `Bgem3EmbeddingProvider` / `BgeRerankerV2M3`
  (`worker/worker/ml/`, sentence-transformers + torch, worker image
  only): the real, fixed-choice models, loaded once per worker process
  and used directly by the ingestion task.
- `WorkerEmbeddingProvider` / `WorkerReranker`
  (`api/app/services/retrieval/remote.py`): thin Celery-RPC clients the
  API process uses at query time (`send_task` + blocking `.get()` in a
  thread) so the API image never imports torch/sentence-transformers --
  see docs/DECISIONS.md P1-002. They call two new worker tasks,
  `supportdesk.embed_texts` / `supportdesk.rerank_pairs`, which hold the
  same lazily-constructed, process-wide singleton model instances the
  ingestion task uses.

Which concrete pair the API's `/v1/retrieval/search` endpoint uses is
selected by `Settings.retrieval_fake_providers` (true in this sandbox's
`api/.env` and in CI; false — i.e. real worker-backed — by default for
`docker-compose.yml`/production). Everywhere a provider is actually
exercised in a test, it is passed in directly as a `Fake*` instance, not
selected through that flag.

**Known limitation (see docs/DECISIONS.md P1-001)**: this sandbox's
network policy blocks `huggingface.co`, so `Bgem3EmbeddingProvider` /
`BgeRerankerV2M3` cannot actually download `BAAI/bge-m3` /
`BAAI/bge-reranker-v2-m3` here. Both classes are fully implemented
against the real libraries and are exactly what a reachable environment
would run unmodified; only the live weights could not be fetched in this
sandbox to prove inference end-to-end.

## Phase 2: Config + tools (plan)

Builds on Phase 0's schema/auth/RLS foundation. Scope: versioned YAML
tenant configuration, three mock tenant backend APIs, OpenAPI-based tool
import with encrypted secrets, a tool HTTP client, and signed webhooks
with retries. No agent/LLM/policy-validator code is added here (Phase 4)
-- `call_tool` makes no policy decisions itself.

- **Config** (`app/services/config/`): `schema.py` defines the strict
  (`extra="forbid"`) Pydantic model for the tenant YAML. `validator.py`
  parses with `ruamel.yaml` (so line numbers survive for error reporting)
  and cross-checks `actions` keys against known tool names (warning, not
  error, if a tool doesn't exist yet -- tools may import after config).
  `service.py` implements validate/create/activate/rollback and
  `get_active_config`, Redis-cached (`app/core/redis.py`) and invalidated
  on activate. Router: `app/routers/config.py`.
- **Tools** (`app/services/tools/`): `openapi_import.py` parses an
  OpenAPI 3.0/3.1 doc (JSON/YAML text or URL, with an SSRF guard on the
  URL path), resolves local `$ref`s, and turns each operation into a
  `tools` row; unmappable operations (multipart, root `oneOf`, etc.) are
  skipped with a reason instead of failing the whole import. Each
  generated input_schema property carries an `x-supportdesk-in` marker
  (`path`/`query`/`body`) so `client.py`'s `call_tool` can route args
  into the right part of the HTTP request without re-deriving it from
  the original spec. Secrets: a new `tenant_secrets` table stores
  Fernet-encrypted values (key `SECRETS_KEY` from env); `tools.secret_ref`
  points at a row by id. Router: `app/routers/tools.py`.
- **Webhooks** (`app/services/webhooks/`): `signing.py` implements the
  `X-SupportDesk-Signature: t=<unix>,v1=<hmac>` scheme (constant-time
  verify). `service.py` is CRUD plus `emit_event`, which fans a tenant
  event out to every enabled, subscribed `webhook_endpoints` row as a
  `webhook_deliveries` row and enqueues the (now implemented)
  `deliver_webhook` Celery task (`worker/worker/webhook_tasks.py`), which
  self-schedules retries (~1m/5m/30m/2h/6h, 6 attempts max) instead of
  using Celery's built-in retry, so each attempt's own backoff timing is
  explicit and testable. Router: `app/routers/webhooks.py`.
- **Mock tenant APIs** (`mock-tenants/<tenant>/`): one small FastAPI app
  per tenant (kapda-co, carefirst-clinic, quicklend), each with seeded
  in-memory fake data, Bearer-token auth, `Idempotency-Key` support on
  POSTs, and `POST /webhooks/supportdesk` that verifies the signature
  above and rejects stale timestamps. Each gets its own Compose service
  (ports 9001-9003) and Dockerfile.
- **New migration**: `tenant_secrets` (id, tenant_id, kind, ciphertext,
  last_four, created_at/updated_at), RLS-protected like every other
  tenant table. A second migration adds `tools.source_url` (nullable) so
  re-import can tell which existing tools came from the same OpenAPI
  spec, to compute the "removed" set without deleting rows (removed
  tools are disabled, not dropped, to preserve their audit trail/secret).
- **Seeds**: `seed/configs/{kapda-co,carefirst-clinic,quicklend}.yaml`
  plus an extended `api/scripts/seed.py` that imports each mock API's
  spec, enables+configures the relevant tool's secret, uploads+activates
  the tenant's config, and registers a webhook endpoint pointing at that
  mock API.

## Phase 4: Agent core

Builds on Phase 1 (retrieval), Phase 2 (config + tools) and Phase 3
(frontend). Scope: the LangGraph agent, a deterministic policy validator,
safe tool execution, conversation persistence, the chat REST/WebSocket
APIs, and extension-point interfaces for Phase 5 (guardrails, handoff,
tracing). Touches `api/app/contracts/` (new), `api/app/llm/` (new),
`api/app/agent/` (new), `api/app/routers/chat*.py`,
`api/app/routers/conversations*.py`, `api/app/services/conversations/`
(new), `api/tests/`, and the chat/conversations/transcript slices of
`web/` and `widget/`. Append-only edits to shared files, decisions
prefixed `P4-`.

### Confirming the Phase 1-3 integration points

Before writing any agent code, the actual signatures of the four
functions this phase depends on were read from source (not assumed from
the prompt) -- three differ from the simplified one-liners the prompt
gives, all recorded as `P4-001` in `docs/DECISIONS.md`:

| Prompt's assumed signature | Actual signature | Where |
|---|---|---|
| `search(tenant_id, query, top_k, rerank_top_n) -> list[RetrievedChunk]` | `search(tenant_id, query, *, top_k, rerank_top_n, embedding_provider, reranker, lexical_limit=20, vector_limit=20, session_factory=None) -> list[RetrievedChunk]` (async) | `app/services/retrieval/service.py` |
| `get_active_config(tenant_id) -> TenantConfig` | `get_active_config(session, tenant_id) -> ActiveConfig \| None` (a Redis-cacheable dataclass, not the ORM model; `.parsed` is the already-validated YAML dict) | `app/services/config/service.py` |
| `call_tool(tenant_id, tool_name, args) -> ToolResult` | `call_tool(session, *, tenant_id, tool_name, args) -> ToolResult` (async; `call_tool` itself generates a fresh random `Idempotency-Key` header per invocation -- it has no notion of a caller-supplied idempotency key) | `app/services/tools/client.py` |
| `emit_event(tenant_id, event, payload)` | `emit_event(session, *, tenant_id, event, data) -> list[WebhookDelivery]` (async) | `app/services/webhooks/service.py` |

The citation shape matches exactly: `{chunk_id, document_id, label}`
(`app/schemas/retrieval.py::CitationOut`, also documented in
`docs/CONTRACTS.md` "Phase 1: Retrieval"). All four are wrapped by thin
adapter functions in `app/agent/integrations.py` so every agent node
calls a function with the exact signature this phase's own interfaces
promise, independent of how the underlying phase's function is actually
shaped.

Two further gaps, also in `P4-001`/`P4-002`:

- Neither mock tenant API (`mock-tenants/*/main.py`) returns an owner
  field (customer id/phone) on any resource -- `Order` and `Loan` are
  bare records with no "who owns this" column, unlike the generic
  "owner field" the prompt's policy-validator spec describes. A small,
  explicit per-tenant ownership fixture (`app/agent/ownership.py`) maps
  `(tenant_slug, resource_id) -> customer_ref`, standing in for what a
  real tenant backend's response would carry; used only by the
  validator's ownership rule.
- The Phase 0 WebSocket contract (`app/schemas/contracts.py`) was
  explicitly never wired up ("Nothing in Phase 0 sends, receives, or
  validates these yet") and Phase 3's frontend built its own
  provisional `WSMessage` union (`web/src/api/pending.ts`) guessing at
  a `client_message`/`agent_token`/`agent_message`/`handoff`/`error`
  shape. Phase 4 defines the real wire protocol exactly as this
  prompt's step 7 specifies (`user.message`, `agent.step`,
  `message.delta`, `message.final`, `handoff.started`, `human.message`,
  `handoff.ended`, `error`) in `app/agent/ws_messages.py`, superseding
  both placeholders; the frontend and widget are updated to match.

### Agent graph

One LangGraph `StateGraph`, checkpointed by `conversation_id` (the
LangGraph `thread_id`) via `langgraph-checkpoint-postgres`'s
`AsyncPostgresSaver`. The checkpoint tables it creates (`checkpoints`,
`checkpoint_writes`, `checkpoint_blobs`) carry no `tenant_id` column and
are therefore outside the RLS tenant-isolation scheme described above;
this is safe in practice because `thread_id` is always a `conversations.id`
UUID (globally unique, never reused across tenants) and no API exposes
these tables directly -- see `docs/DECISIONS.md` `P4-003`.

```mermaid
stateDiagram-v2
    [*] --> guard
    guard --> handoff: refuse / handoff verdict
    guard --> route: allow (masked_text set)
    route --> retrieve: intent in {question, action}
    route --> plan: intent = small_talk
    route --> handoff: intent = human_requested
    retrieve --> plan
    plan --> validate: tool call proposed
    plan --> respond: no tool call proposed
    validate --> tool: verdict = allow
    validate --> plan: verdict = deny (re-plan wording, no retry of same call)
    validate --> handoff: verdict = escalate
    tool --> plan: result folded back in (max 3 tool steps/turn)
    respond --> handoff: require_citation unmet, or decide_handoff says so
    respond --> [*]: final TurnResult
    handoff --> [*]: escalated, customer told a human will take over
```

If `HandoffService.is_bot_paused(tenant_id, conversation_id)` is true on
entry, the graph is skipped entirely: the turn only stores the inbound
message and returns a `TurnResult` with `handed_off=true` and no new bot
reply (a human is already driving the conversation).

### One chat turn, sequence

```mermaid
sequenceDiagram
    participant C as Customer (widget/WS)
    participant WS as /v1/chat/ws
    participant Svc as run_turn (services/conversations)
    participant G as Agent graph
    participant R as Phase 1 search()
    participant V as Policy validator
    participant T as Phase 2 call_tool()
    participant DB as Postgres (RLS)

    C->>WS: {"type":"user.message", text, client_msg_id}
    WS->>Svc: run_turn(tenant_id, conversation_id, text, customer_ref, client_msg_id)
    Svc->>DB: same client_msg_id already stored? -> return stored TurnResult
    Svc->>G: ainvoke(state, config={thread_id: conversation_id})
    G->>G: guard (mask PII, injection score)
    WS-->>C: agent.step {guard, done}
    G->>R: search(tenant_id, masked query, top_k, rerank_top_n)
    WS-->>C: agent.step {retrieve, done, citations}
    G->>G: plan (LLMClient.complete, tools=enabled ToolSpecs)
    G->>V: validate(config, tool, args, context)
    WS-->>C: agent.step {validate, done, verdict, rule}
    alt verdict = allow
        G->>T: call_tool(session, tenant_id, tool_name, args)
        WS-->>C: agent.step {tool, done, result}
    else verdict = escalate/deny
        G->>G: skip tool, note in actions
    end
    G->>G: respond (check_grounding, decide_handoff)
    Svc->>DB: INSERT messages/actions/usage_events (masked, RLS-scoped)
    alt handed_off
        G->>Svc: HandoffService.escalate(...)
        WS-->>C: handoff.started {reason}
    end
    WS-->>C: message.final {TurnResult}
```

### New packages

- `app/contracts/`: `models.py` (every dataclass/pydantic model the
  prompt's "Interfaces to create" section lists), `llm.py` (the
  `LLMClient` protocol + `ChatMsg`/`ToolSpec`/`ToolCall`/`LLMResponse`),
  `guardrails.py` (`Guardrails` protocol + `BasicGuardrails`),
  `handoff.py` (`HandoffService` protocol + `DbHandoffService`),
  `tracer.py` (`Tracer` protocol + `LogTracer`), `registry.py`
  (`get_llm`/`get_guardrails`/`get_handoff_service`/`get_tracer`, chosen
  by `Settings`), `testing.py` (`FakeLLM`).
- `app/llm/`: `openai_compatible.py`, `anthropic.py` -- concrete
  `LLMClient` implementations, both async, both with tool-calling,
  JSON-schema structured output, a 30s timeout and bounded retry/backoff
  on 429/5xx.
- `app/agent/`: `integrations.py` (adapters described above),
  `ownership.py` (ownership fixture), `policy.py` (the validator),
  `graph.py` (the LangGraph graph + node functions), `ws_messages.py`
  (the real WebSocket wire types), `checkpointer.py` (Postgres
  checkpointer setup/grant).
- `app/services/conversations/`: `service.py` (`run_turn`, idempotency,
  persistence of messages/actions/usage_events), `read.py` (the
  `GET /v1/conversations[/…]` read models).
- `app/routers/chat.py` (`POST /v1/chat/messages`, `WS /v1/chat/ws`),
  `app/routers/conversations.py` (`GET /v1/conversations`,
  `GET /v1/conversations/{id}`).
- New migration `add_phase4_agent_columns`: `messages.client_msg_id`
  (nullable text, unique per tenant+conversation when present),
  `messages.steps` (jsonb, the `AgentEvent` list), `actions.idempotency_key`
  (nullable text, unique per tenant+conversation when present),
  `usage_events.conversation_id` (nullable uuid) and
  `usage_events.event_metadata` (jsonb, named to avoid colliding with
  SQLAlchemy's reserved `Base.metadata`) for token/tool-call accounting per
  conversation. `actions.executed_at IS NOT NULL` is reused as "executed"
  rather than adding a redundant boolean column.

## Phase 5: Guardrails and handoff

Swaps `BasicGuardrails`/`DbHandoffService`/`LogTracer` for production
implementations entirely behind the Phase 4 `Guardrails`/`HandoffService`/
`Tracer` protocols (`app/contracts/`, unchanged) and adds the human
handoff inbox, Langfuse tracing and usage metering. `app/agent/graph.py`
is untouched -- every new component is reached exactly the way Phase 4's
defaults were: `get_guardrails()`/`get_handoff_service()`/`get_tracer()`.

### Handoff state diagram

```mermaid
stateDiagram-v2
    [*] --> bot: conversation created
    bot --> open: Guardrails.decide_handoff -> handoff\n(HandoffService.escalate)
    open --> claimed: POST /v1/handoffs/{id}/claim\n(agent_name; 409 if already claimed)
    claimed --> resolved: POST /v1/handoffs/{id}/resolve
    resolved --> bot: hand_back_to_bot=true\n(is_bot_paused() -> false again)
    resolved --> closed: hand_back_to_bot=false\n(conversations.status=closed)
    claimed --> claimed: POST /v1/handoffs/{id}/reply\n(human_agent message, conv:{id} relay)
```

`bot`/`closed` above are `conversations.status` (`ConversationStatus`,
Phase 0); `open`/`claimed`/`resolved` are the new `handoffs.status`
(`HandoffStatus`, this phase's migration). A conversation can only ever
have one *open-or-claimed* handoff at a time in practice (the bot is
paused -- `is_bot_paused()` -- the instant one is created), though the
schema doesn't hard-enforce that with a constraint; `resolve` is the only
transition back out of `claimed`, and it always closes exactly one
handoff row, never reopens a resolved one.

Every transition (`escalate`/`claim`/`reply`/`resolve`) writes one
`audit_log` row (`actor`, `action`, `target=handoff_id`, `diff`) and
publishes on `WS /v1/handoffs/ws` (`handoff.created`/`handoff.updated`);
`claim`/`reply`/`resolve` additionally publish onto the *customer's own*
`conv:{conversation_id}` Redis channel (the one `WS /v1/chat/ws` already
relays from -- `app/contracts/handoff.py::redis_channel_for`), so a human
agent's reply reaches the customer live without the customer's socket
knowing anything changed about how the bot does.

### PII data flow

```
customer message (raw text)
        │
        ▼
Guardrails.guard_input(tenant_id, text)        <- the ONLY two args the
        │                                         frozen protocol passes
        │  1. PiiMasker.mask(text)                 (see "Known protocol
        │     - Presidio analyzer (spaCy NLP        gaps" below)
        │       `en_core_web_sm`) + custom
        │       India recognizers (PAN, Aadhaar
        │       w/ Verhoeff, phone, IFSC, UPI,
        │       card w/ Luhn) -> PIIEntity list
        │     - regex-only fallback (same
        │       interface) if the spaCy model
        │       can't load -- see P5-001
        │  2. Vault.get_or_create_placeholder(
        │       tenant_id, pii_type, raw_value)
        │       -> stable "<TYPE_N>" placeholder
        │       (DB round trip: SELECT by
        │       sha256(raw_value), INSERT+encrypt
        │       with Fernet if new)
        │  3. masked_text = raw text with every
        │     entity span replaced by its
        │     placeholder
        ▼
GuardResult{masked_text, pii_entities, injection_score, verdict}
        │
        ├─► stored as the `messages` row (masked=true) -- raw value
        │   never reaches the DB, logs, or a trace span
        ├─► the only text any LLM prompt ever contains (route/plan nodes)
        └─► FakeLLM.calls records only masked_text in tests, never the
            raw value -- see api/tests/test_pii_leak.py
```

`mask_for_logs(text)` (the `Guardrails` protocol's third surface) runs the
same masking pipeline so `Tracer`/structured logs get an identically
masked string, never a decrypted one.

**Known protocol gap** (see docs/DECISIONS.md P5-002/P5-004, not worked
around by changing any frozen file): `guard_input`/`decide_handoff` never
receive a `conversation_id`, so the vault is scoped per-tenant (every
occurrence of the same real value across every conversation for that
tenant gets the same placeholder -- a strict superset of "stays
consistent within a conversation"), and nothing in this phase's own files
can resolve a placeholder back to its real value inside `tool_node`'s
actual HTTP call (`app/agent/integrations.py::call_tool`, outside this
phase's file areas) -- `VaultService.resolve()` exists and is tested, but
is not wired into that call site.

### New packages

- `app/guardrails/`: `pii.py` (`PiiMasker` -- Presidio + custom India
  recognizers, regex fallback), `vault.py` (`VaultService` -- encrypted
  per-tenant placeholder store), `injection.py` (`InjectionDetector` --
  layered heuristics + `get_llm()` classifier), `grounding.py`
  (`GroundingJudge` -- `get_llm()`-based claim-by-claim check, regex
  fallback), `service.py` (`ProductionGuardrails`, composing all four
  behind the `Guardrails` protocol).
- `app/handoff/service.py`: `ProductionHandoffService` (`HandoffService`
  protocol's `escalate`/`is_bot_paused`, plus `list_handoffs`/`claim`/
  `reply`/`resolve` for the REST/WS routers).
- `app/tracing/langfuse_tracer.py`: `LangfuseTracer` (`Tracer` protocol),
  falling back to `LogTracer` behavior (never failing the request) if
  Langfuse is unreachable or unconfigured.
- `app/usage/service.py`: `get_usage_summary` (direct aggregation over
  `usage_events`/`conversations`/`handoffs`, always the source of truth)
  + a Redis-cached rollup the Celery task below warms.
- `app/routers/handoffs.py` (`GET/POST /v1/handoffs...`,
  `WS /v1/handoffs/ws`), `app/routers/usage.py` (`GET /v1/usage`).
- `worker/worker/usage_tasks.py`: `rollup_usage_daily` (per-tenant daily
  aggregation, cached in Redis; `GET /v1/usage` recomputes from raw
  tables regardless, so a stale/missing cache can never make the two
  disagree -- see P5-007).
- New migration `phase5_handoff_columns_and_vault_entries`:
  `handoffs.status` (`HandoffStatus` enum), `handoffs.summary` (the long
  context blurb; `handoffs.reason` is now the short reason text, not
  reused for both as Phase 4's `DbHandoffService` did), `handoffs.claimed_at`;
  new `vault_entries` table (RLS, same `tenant_isolation` policy as every
  other tenant-owned table).

## Phase 7: Deploy and demo readiness

Production-grade images, a Caddy-fronted Compose stack, app-hardening
middleware, a release pipeline, backups and a one-command VPS deploy --
no application behavior changed beyond the new middleware. See
`docs/DEPLOY.md` for the full walkthrough and `docs/DECISIONS.md`'s
"Phase 7" section (P7-001 onward) for every non-obvious choice.

### Production topology

```
Internet
   │ HTTPS (443) + HTTP->HTTPS redirect (80)
   ▼
Caddy (only published service -- non-root, CAP_NET_BIND_SERVICE)
   ├─ /                      -> web     (static React app, nginx, :8080)
   ├─ /widget.js, /widget-*.js -> widget (static widget.js, nginx, :8080)
   ├─ /v1/*, /health, /ready -> api      (FastAPI/uvicorn, :8000)
   └─ /demo-tenants/*        -> kapda-co-mock / carefirst-clinic-mock /
                                 quicklend-mock   (profile: demo)

api, worker  -> postgres (pgvector, RLS) + redis       -- never published
migrate      -> one-shot `alembic upgrade head`, runs once before api/worker start
langfuse(+its own postgres) -- optional, profile: tracing, not yet routed by Caddy
```

Every service except `caddy` has no `ports:` section in
`docker-compose.prod.yml` at all (P7-002). Migrations never run from
`api`/`worker`'s own container start in production
(`MIGRATE_ON_START=false`, gated in `api/docker-entrypoint.sh`) -- only
from the dedicated `migrate` job, exactly once per deploy.

### Images

Root `Dockerfile` (api/worker, multi-stage) now syncs each target's own
`uv` workspace member separately (`--package supportdesk-api` /
`--package supportdesk-worker`) instead of one shared venv for both, so
the `api` image no longer carries worker-only ML dependencies it never
imports (P7-001). `web`/`widget/Dockerfile` (the latter new this phase)
build their Vite bundle and serve it via nginx on an unprivileged port;
`mock-tenants/Dockerfile` and the new `deploy/caddy/Dockerfile` round out
the set. Every image: multi-stage where it matters, non-root (numeric
UID), an intrinsic `HEALTHCHECK`, and
`org.opencontainers.image.{version,revision,source}` labels.

### App hardening (`api/app/middleware/`, new package)

Four self-contained ASGI middlewares (P7-004), registered in
`app/main.py` with four `add_middleware` calls plus one
`logging.Filter`, touching no existing route/service/model:

- `request_id.py`: assigns/echoes `X-Request-ID`; exposes it to every
  log line via a contextvar + `logging.Filter`.
- `security_headers.py`: `X-Content-Type-Options`, `X-Frame-Options`,
  `Referrer-Policy`, `Permissions-Policy`, `Strict-Transport-Security` on
  every response, including error responses.
- `rate_limit.py`: Redis-backed, per-API-key (hashed) and per-IP,
  fixed-window counters for `/v1/chat/*` and `/v1/admin`+`/v1/api-keys`
  -- 429 + `Retry-After` over budget. Disabled by default in every test
  (P7-005) since httpx's `ASGITransport` never sets a real client
  socket; re-enabled directly by its own tests.
- `body_limit.py`: a `Content-Length` fast path plus a streaming cap (a
  missing/lying header doesn't help) -> 413, with `/v1/documents` (file
  upload) given a much larger budget than the rest of the JSON API.

### Release pipeline

`.github/workflows/release.yml`: on a `v*` tag, builds all 8 production
images, pushes each to `ghcr.io` tagged with both the exact tag and the
git SHA, generates an SPDX SBOM per image, scans each with Trivy (fails
on a CRITICAL finding), and publishes a GitHub Release with an
auto-generated changelog and every SBOM attached.

### Deploy and ops (`deploy/`)

`bootstrap-vps.sh` (one-time VPS setup), `deploy.sh` (pulls a tag, backs
up, migrates, rolling-restarts, health-checks `/ready`, automatically
rolls back to the last successfully deployed tag on failure --
`deploy/.last-deployed-tag`, never committed), `backup.sh`/`restore.sh`
(nightly `pg_dump`, 7-day retention, restore into a named database),
`demo-reset.sh` (truncates all tenant data and reseeds the three demo
tenants -- refuses to run without an explicit confirmation env var).
