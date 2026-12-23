# API & Message Contracts

## Error format

Every error response from the API (validation errors, auth failures,
not-found, conflicts) uses the same envelope:

```json
{
  "error": {
    "code": "forbidden",
    "message": "API key is missing required scope: admin",
    "details": { "required_scope": "admin", "scopes": ["widget"] }
  }
}
```

`code` is a short machine-readable slug (`unauthorized`, `forbidden`,
`not_found`, `conflict`, `validation_error`, ...), `message` is
human-readable, `details` is free-form and often empty (`{}`).
Implemented in `api/app/core/errors.py`.

## Phase 0 HTTP endpoints

The source of truth is the generated OpenAPI document,
`api/openapi.json` (`make gen-api` regenerates it; CI fails if it's out
of date with the running app). Summary:

| Method | Path                 | Auth                          | Notes |
|--------|----------------------|--------------------------------|-------|
| GET    | `/health`            | none                            | always `{"status": "ok"}` |
| GET    | `/ready`             | none                            | 200 if DB+Redis reachable, else 503 |
| POST   | `/v1/admin/tenants`  | `PLATFORM_ADMIN_TOKEN` bearer   | creates a tenant + its first admin API key (shown once) |
| POST   | `/v1/api-keys`       | API key, scope `admin`          | issues a new key (admin or widget), shown once |
| GET    | `/v1/api-keys`       | API key, scope `admin`          | lists the caller's tenant's keys (hashes never returned) |
| DELETE | `/v1/api-keys/{id}`  | API key, scope `admin`          | revokes a key (sets `revoked_at`); 404 if it belongs to another tenant |
| GET    | `/v1/me`             | API key, any scope              | tenant + key info for the caller |

Auth header on every API-key-protected endpoint: `Authorization: Bearer
<key>`. Admin keys look like `sd_live_...` and default to scope
`["admin"]`; widget keys look like `sd_pub_...` and default to
`["widget"]`. See `docs/DECISIONS.md` D-003.

## Cross-service contracts (defined, not wired up in Phase 0)

`api/app/schemas/contracts.py` fixes the shape of messages later phases
will send across a process boundary. Nothing in Phase 0 sends, receives,
or validates these yet -- they exist so the boundaries already agree on a
schema.

### WebSocket chat messages

A future `/v1/conversations/{id}/ws` channel between a widget/client and
the agent:

- `WSClientMessage` -- client sends a chat message into a conversation.
- `WSAgentToken` -- one streamed token of the agent's reply.
- `WSAgentMessage` -- a complete reply, with `citations: list[WSCitation]`
  pointing at `chunks` rows (`chunk_id`, `document_id`, `section`, `page`).
- `WSHandoff` -- agent hands off to a human (`reason`, `confidence`).
- `WSError` -- a structured error on the socket.

`WSMessage` is the union of all of these.

### Celery task payloads

Every payload carries `tenant_id` so `worker/worker/tenant_context.py`'s
`with_tenant_context` decorator can set RLS context (`SET LOCAL
app.tenant_id` equivalent) before the task body runs a single query.

- `IngestDocumentPayload` (`ingest_document` task, later phase): chunk a
  document, embed each chunk, mark `documents.status` ready/failed.
- `DeliverWebhookPayload` (`deliver_webhook` task, later phase): POST one
  event to one `webhook_endpoints` row, tracked via `webhook_deliveries`
  (`status`, `attempts`, `last_error`).

### Webhook event bodies

What `deliver_webhook` will eventually POST to a tenant's configured
endpoint, wrapped in `WebhookEventEnvelope` (`event`, `occurred_at`,
`tenant_id`, `data`):

- `conversation.escalated` -> `ConversationEscalatedEvent`
  (`conversation_id`, `handoff_id`, `reason`, `confidence`)
- `action.executed` -> `ActionExecutedEvent`
  (`action_id`, `conversation_id`, `tool_name`, `verdict`, `result`)
- `conversation.closed` -> `ConversationClosedEvent`
  (`conversation_id`, `closed_reason`)

## Phase 1: Retrieval

### HTTP endpoints

| Method | Path                      | Auth                  | Notes |
|--------|---------------------------|------------------------|-------|
| POST   | `/v1/documents`           | API key, scope `admin` | Multipart upload (pdf/docx/html/md/txt, max 20MB); `202` with `{id, filename, status: "uploaded"}`; enqueues `ingest_document` |
| GET    | `/v1/documents`           | API key, scope `admin` | Paginated (`limit`, `offset`) |
| GET    | `/v1/documents/{id}`      | API key, scope `admin` | 404 if it belongs to another tenant |
| DELETE | `/v1/documents/{id}`      | API key, scope `admin` | Deletes the row (chunks cascade via FK), the stored file, writes `audit_log` |
| POST   | `/v1/retrieval/search`    | API key, scope `admin` | `{query, top_k?, rerank_top_n?}` -> cited hybrid-search results; `403` for widget-scope keys |

### `search()` and `RetrievedChunk`

`app/services/retrieval/service.py::search(tenant_id, query, top_k=8,
rerank_top_n=4, embedding_provider, reranker) -> list[RetrievedChunk]`
is the function both `POST /v1/retrieval/search` and the future Phase 4
agent call (in-process, not over HTTP). `RetrievedChunk`
(`app/schemas/retrieval.py`):

```json
{
  "chunk_id": "uuid",
  "document_id": "uuid",
  "filename": "refund-policy.pdf",
  "section": "3. Refund Process > 3.2 International returns",
  "page": 4,
  "content": "...",
  "lexical_rank": 1,
  "vector_rank": 3,
  "rrf_score": 0.0318,
  "rerank_score": 0.91
}
```

`lexical_rank`/`vector_rank` are `null` when the chunk only appeared in
the other retrieval path. Fusion is Reciprocal Rank Fusion (k=60);
reranking runs on the fused top `top_k`, and the final list is the top
`rerank_top_n` by `rerank_score`.

### Citation shape

`app/services/retrieval/citations.py::citation_for(...)` turns a
`RetrievedChunk` into the structured citation object stored in
`messages.citations` (jsonb array) and referenced by `WSCitation`
above -- `label` is a human-readable string
(`format_citation()`, e.g. `"Refund Policy §3.2, p.4"`), derived from
the document's filename (title-cased) plus the chunk's `section`'s
leaf heading number (if any) and `page` (if any):

```json
{
  "chunk_id": "uuid",
  "document_id": "uuid",
  "label": "Refund Policy §3.2, p.4"
}
```

`POST /v1/retrieval/search`'s response wraps each `RetrievedChunk` with
its `citation` under this shape (`RetrievedChunkOut` in
`app/schemas/retrieval.py`).

### Lexical retrieval and BM25

`chunks.tsv` is `to_tsvector('simple', content)` (not `'english'` --
see `docs/DECISIONS.md` P1-003), ranked with `ts_rank_cd`. This is a
reasonable approximation of BM25-style ranking but is **not** BM25:
`ts_rank_cd` does not implement BM25's term-frequency saturation or
document-length normalization formula, and `'simple'` does no
stemming/stopword removal at all (not even for English) -- the
multilingual requirement (no mangling Hindi/Gujarati tokens) is
prioritized over the ranking-quality gains `'english'` would give for
English-only content. Reranking is expected to recover most of the
resulting precision loss.

## Phase 4: Agent core

### Phase 4 interfaces (`api/app/contracts/`)

Binding names for Phase 5 -- Phase 5 is expected to depend on these
protocols/models, not on `app/agent/`'s concrete graph or
`app/services/conversations/`'s persistence directly.

**LLM** (`app/contracts/llm.py`, `app/contracts/models.py`):
`ChatMsg{role: system|user|assistant|tool, content, tool_call_id?}`,
`ToolSpec{name, description, input_schema}`, `ToolCall{id, name, args}`,
`LLMUsage{input_tokens, output_tokens}`, `LLMResponse{text, tool_calls,
parsed, usage, model}`. Protocol `LLMClient.complete(messages, *,
tools=None, response_schema=None, temperature=0.0) -> LLMResponse`
(async). Implementations: `OpenAICompatibleLLM`, `AnthropicLLM`
(`app/llm/`), `FakeLLM` (`app/contracts/testing.py`, tests/CI only).
Selected by `LLM_PROVIDER` (`openai_compatible`|`anthropic`|`fake`),
`LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`.

**Guardrails** (`app/contracts/guardrails.py`): `PIIEntity{type, start,
end}`, `GuardResult{masked_text, pii_entities, injection_score 0-1,
verdict: allow|refuse|handoff, reason}`, `GroundingResult{score 0-1,
supported, unsupported_claims}`, `HandoffDecision{handoff, reason,
confidence}`. Protocol `Guardrails`: `guard_input(tenant_id, text)`,
`check_grounding(tenant_id, answer, sources)`,
`decide_handoff(tenant_id, config, *, user_text, intent, grounding,
validator_verdict, model_confidence)`, `mask_for_logs(text)`. **Phase 5
is expected to replace** `BasicGuardrails` (regex PII masking + keyword
injection heuristic + sentence-citation-marker grounding) with a real
model-backed implementation behind the same protocol.

**Handoff** (`app/contracts/handoff.py`): Protocol `HandoffService`:
`escalate(tenant_id, conversation_id, reason, confidence, summary) ->
UUID`, `is_bot_paused(tenant_id, conversation_id) -> bool`. **Phase 5 is
expected to replace** `DbHandoffService` with a richer claim/reply
workflow (the frontend's handoff inbox stays MSW-mocked until then --
see "Frontend wiring" below). `redis_channel_for(conversation_id)` ->
`"conv:{conversation_id}"`, published to on escalate and relayed by `WS
/v1/chat/ws` so a human agent's reply (Phase 5) reaches an open socket.

**Tracing** (`app/contracts/tracer.py`): Protocol `Tracer.trace(tenant_id,
conversation_id, name)` -> async context manager (`TraceContext`) with
`.span(name, input=None, output=None, metadata=None)` (itself an async
context manager, `TraceSpan`, with `.set_output()`/`.set_metadata()`)
and `.url`. **Phase 5 is expected to replace** `LogTracer` (structured
JSON log lines, PII-masked, `url=None`) with a real tracer (e.g.
Langfuse/LangSmith); `TurnResult.trace_url` is already wired through.

**Agent models** (`app/contracts/models.py`): `PolicyVerdict{verdict:
allow|deny|escalate, reason, rule}`, `Citation{chunk_id, document_id,
label}` (matches `app/schemas/retrieval.py::CitationOut` exactly),
`ActionRecord{tool_name, args, verdict, reason, result_summary,
executed}`, `AgentEvent{step: guard|route|retrieve|plan|validate|tool|
respond|handoff, status: started|done|failed, detail, ts}`,
`TurnResult{conversation_id, message_id, text, citations, actions,
handed_off, handoff_reason, confidence, grounding_score, steps,
trace_url}`.

**Registry** (`app/contracts/registry.py`): `get_llm()`,
`get_guardrails()`, `get_handoff_service()`, `get_tracer()` -- the one
module Phase 5 is expected to change (new classes slotted in here)
without touching `app/agent/graph.py`, which only ever calls these four
functions.

### Phase 1/2 integration points, as actually adapted (see docs/DECISIONS.md P4-001)

`app/agent/integrations.py` wraps the real Phase 1/2 functions to match
these exact signatures (the real ones differ -- see ARCHITECTURE.md):

- `search(tenant_id, query, top_k, rerank_top_n) -> list[RetrievedChunk]`
- `get_active_config(session, tenant_id) -> ActiveConfig | None`
- `call_tool(session, tenant_id, tool_name, args) -> ToolResult`
- `emit_event(session, tenant_id, event, payload) -> None`

### Policy validator

`app/agent/policy.py::validate(config, tool, args, context) ->
PolicyVerdict` -- pure, deterministic, never raises. `context:
ValidationContext{customer_ref, facts, input_schema,
owner_customer_ref, fact_error}` is built by `app/agent/facts.py::
fetch_facts()` (the only part of this that does real I/O). Checks, in
order, first failure wins:

1. Action exists in config and `allowed: true` -- otherwise **deny**
   (`actions.<tool>` / `actions.<tool>.allowed`).
2. A configured `max_amount_inr` (or future numeric limit) exceeded ->
   **escalate** (`actions.<tool>.max_amount_inr`).
3. Each `requires` item checked against `context.facts` -- missing or
   unmet -> **escalate** (`actions.<tool>.requires.<name>`); a
   fact-fetch error (`context.fact_error`) also escalates here.
4. `args` validated against the tool's real `input_schema` -- invalid,
   or no schema known at all (tool not enabled) -> **deny** /
   **escalate** (`tools.<tool>.input_schema`).
5. Ownership: `context.owner_customer_ref` (when not `None`) must equal
   `context.customer_ref` -- mismatch -> **deny**
   (`ownership.customer_ref_mismatch`).
6. Anything else (including any internal error, caught) -> **allow**, or
   **escalate** (`validator.internal_error`) on an unexpected exception.
   Never allows by default.

### Agent graph

LangGraph `StateGraph`, nodes `guard -> route -> retrieve -> plan ->
validate -> tool -> respond -> handoff`, checkpointed by
`conversation_id` via `langgraph-checkpoint-postgres` (see
docs/ARCHITECTURE.md for the full state diagram, docs/DECISIONS.md P4-003
for the checkpoint tables' RLS boundary). At most `MAX_TOOL_STEPS=3`
validate/tool round trips per turn; a `deny` verdict loops back to `plan`
(never retries the identical call); an `escalate` verdict or a failed
node always reaches `handoff`.

### Chat APIs

| Method | Path | Auth | Notes |
|--------|------|------|-------|
| POST | `/v1/chat/messages` | API key, any scope | `{conversation_id?, text, customer_ref?, client_msg_id}` -> `TurnResult` |
| WS | `/v1/chat/ws?key=<api_key>&conversation_id=<uuid>?` | `?key=` query param, any scope | see below |
| GET | `/v1/conversations?status=&cursor=&limit=` | API key, scope `admin` | cursor = previous page's last `created_at` (ISO 8601) |
| GET | `/v1/conversations/{id}` | API key, scope `admin` | `{conversation, messages[{id, role, content, citations, created_at, steps}], actions}` |

`status` is one of the real `conversations.status` values (`bot`,
`handoff`, `closed`) -- not the placeholder `open`/`escalated`/`resolved`
Phase 3's frontend guessed (`web/src/api/pending.ts`, now updated).

A widget key can `POST`/open a WS for any conversation it created, but
not one with a *different* customer's `customer_ref` already set on it
(a widget key is shared tenant-wide, not per-customer -- RLS alone only
stops cross-*tenant* access); only an admin-scoped key can list/read
conversations.

### WebSocket wire protocol (`app/agent/ws_messages.py`)

Client -> server: `{"type": "user.message", "text", "client_msg_id"}`.

Server -> client, in this order per turn: zero or more `{"type":
"agent.step", "event": <AgentEvent>}`, then one `{"type":
"message.delta", "text"}` per word of the final answer (re-chunked, not
real token streaming -- see docs/DECISIONS.md P4-005), then `{"type":
"handoff.started", "reason"}` if this turn handed off, then exactly one
`{"type": "message.final", "result": <TurnResult>}`. Also, at any time:
`{"type": "human.message", "text", "agent_name"}` and `{"type":
"handoff.ended"}` (both relayed from the Redis channel
`conv:{conversation_id}` -- nothing publishes these yet in Phase 4;
Phase 5's human-agent reply flow is expected to), and `{"type": "error",
"code", "message"}`. Heartbeat: `{"type": "ping"}` every
`CHAT_WS_HEARTBEAT_SECONDS` (default 20s). Rate limit: at most
`CHAT_WS_RATE_LIMIT_MESSAGES` (default 20) `user.message`s per
`CHAT_WS_RATE_LIMIT_WINDOW_SECONDS` (default 10s) per connection, else
`{"type": "error", "code": "rate_limited", ...}`.

### Idempotency

The same `client_msg_id` sent twice for the same `conversation_id`
(REST or WS, either one) returns the exact stored `TurnResult` from the
first time (including its `actions`) and never calls `call_tool` again.
Enforced by: a partial unique index on `messages(tenant_id,
conversation_id, client_msg_id, role)` (both the user and assistant row
of one turn carry the same `client_msg_id`), a lookup for an existing
assistant reply before the agent graph ever runs, and
`actions.idempotency_key = "{conversation_id}:{client_msg_id}:{tool_name}"`
(also unique per tenant+conversation) recorded on every executed action.

### Frontend wiring

`web/src/api/pending.ts`'s Phase 4/5 placeholder types
(`ConversationStatus`, `ConversationMessage`, `Citation`, `ActionCall`,
`WSMessage` and friends) are replaced with the real shapes above.
`VITE_USE_MOCKS_CONVERSATIONS=false` switches the conversations
list/detail screens and the chat playground/widget to the real API;
`/v1/handoffs/{id}/{claim,reply,resolve}` stay MSW-mocked (no real
endpoint exists yet -- Phase 5).

## Phase 5: Guardrails and handoff

### Registry defaults (`api/app/contracts/registry.py`)

`get_guardrails()`/`get_handoff_service()`/`get_tracer()` now default to
the production implementations below (selectable back to Phase 4's
`Basic*`/`Db*`/`Log*` via `GUARDRAILS_IMPL`/`HANDOFF_SERVICE_IMPL`/
`TRACER_IMPL=basic`). `app/agent/graph.py` is unchanged; every call site
still only ever calls these three functions (plus `get_llm()`).

### Guardrails (`api/app/guardrails/`)

`ProductionGuardrails` implements the unchanged `Guardrails` protocol:

- `guard_input`: Presidio (spaCy `en_core_web_sm` NLP) + custom India
  recognizers (PAN, Aadhaar w/ Verhoeff, Indian mobile numbers, IFSC, UPI
  IDs) plus the built-in Luhn-validated `CREDIT_CARD`/`EMAIL_ADDRESS`/
  `PERSON` recognizers, with a regex-only fallback (`RegexPiiEngine`,
  same checksum validation, no spaCy/Presidio dependency) if the model
  can't load (`PII_ENGINE=regex` forces it; auto-fallback is logged).
  Every detected span is replaced by a stable `<TYPE_N>` placeholder (the
  vault below), then layered prompt-injection scoring runs (heuristic
  categories -- instruction override, role play, system-prompt
  extraction, encoded payloads, tool coercion, each in English/Hindi/
  Hinglish -- plus `get_llm()` consulted only when the heuristic score
  falls in `INJECTION_LLM_LOWER_THRESHOLD <= score <
  INJECTION_LLM_UPPER_THRESHOLD`, i.e. "ambiguous"); `score >=
  INJECTION_REFUSE_THRESHOLD` (default 0.6) -> `verdict="refuse"`.
- `check_grounding`: an LLM judge (`GroundingJudge`, `get_llm()`,
  `[[GROUND]]`-tagged prompt) classifies each sentence of the answer as a
  factual claim or not, and whether a factual claim carries a valid
  citation marker; falls back to Phase 4's citation-marker regex if the
  judge's structured output is missing/malformed or the call fails.
  `GROUNDING_SUPPORT_THRESHOLD` (default 0.6) gates `supported`.
- `decide_handoff`: low grounding, low confidence, an `escalation.topics`
  keyword match, `validator_verdict == "escalate"`, and
  `intent == "human_requested"` -- same five criteria `BasicGuardrails`
  already checked (same `_CONFIG`/test matrix in
  `api/tests/test_production_guardrails.py`). "Repeated failures in one
  conversation" (the prompt's sixth criterion) is **not** implemented --
  see docs/DECISIONS.md P5-004: neither `decide_handoff` nor `guard_input`
  receives a `conversation_id`, so there is no correct way to key a
  per-conversation counter without changing a frozen file.
- `mask_for_logs`: same masking pipeline, but a non-reversible `<TYPE>`
  placeholder (no vault round trip -- the `Tracer` protocol's `mask`
  callable is sync and carries no tenant context).

**Vault** (`api/app/guardrails/vault.py`, `VaultService`, table
`vault_entries`): `get_or_create_placeholder(tenant_id, pii_type,
raw_value) -> "<TYPE_N>"` (Fernet-encrypted at rest, looked up by
`sha256(raw_value)`, RLS-scoped like every tenant-owned table) and
`resolve(tenant_id, placeholder) -> raw_value | None`. Scoped per-tenant,
not per-conversation (the "known protocol gap" above) -- a strict
superset of "stays consistent within a conversation". `resolve()` is not
currently called from the live agent turn (would need changes to
`app/agent/integrations.py::call_tool`, outside this phase's file areas).

### Handoff (`api/app/handoff/service.py`)

`ProductionHandoffService` implements `HandoffService.escalate`/
`is_bot_paused` (unchanged signatures) plus a router-facing surface
(`list_handoffs`/`claim`/`reply`/`resolve`, not part of the frozen
protocol):

| Method | Path | Auth | Notes |
|--------|------|------|-------|
| GET | `/v1/handoffs?status=open\|claimed\|resolved&cursor=&limit=` | scope `admin` | `{items: [{id, conversation_id, reason, confidence, summary, status, assigned_to, created_at, claimed_at, resolved_at, customer_ref, last_message_preview}], next_cursor}` |
| POST | `/v1/handoffs/{id}/claim` | scope `admin` | `{agent_name}` -> the handoff; 409 if claimed by a *different* agent (idempotent if the same one re-claims); 404 if not found/cross-tenant |
| POST | `/v1/handoffs/{id}/reply` | scope `admin` | `{content}` -> the stored message (`role="human_agent"`); 409 unless `status="claimed"` (see docs/DECISIONS.md P5-005 for why "only the claimer" can't check a caller-supplied agent identity -- none exists in this request) |
| POST | `/v1/handoffs/{id}/resolve` | scope `admin` | `{hand_back_to_bot}` -> the handoff; `true` sets `conversations.status="bot"` and publishes `handoff.ended` on `conv:{id}`; `false` sets it to `"closed"`; 409 if already resolved |
| WS | `/v1/handoffs/ws?key=<admin_api_key>` | `?key=` query param, scope `admin` required | `{"type": "handoff.created"\|"handoff.updated", "handoff": <above shape>}`, `{"type": "conversation.message", "conversation_id", "message": {id, conversation_id, role, content, created_at}}` |

Every transition writes one `audit_log` row (`actor`, `action` one of
`handoff.created`/`handoff.claimed`/`handoff.reply`/`handoff.resolved`,
`target=handoff_id`, `diff`). `reply` additionally publishes
`{"type": "human.message", "text", "agent_name"}` on
`conv:{conversation_id}` (the same channel `WS /v1/chat/ws` already
relays from -- Phase 4's `WSHumanMessage`, unused until now) so the
customer sees it live; `resolve(hand_back_to_bot=true)` publishes
`{"type": "handoff.ended"}` there too (Phase 4's `WSHandoffEnded`).
`escalate` (called from the agent graph's `handoff` node, unchanged)
still publishes `{"type": "handoff.started", "reason"}` on the same
channel, same as Phase 4's `DbHandoffService`.

### Usage (`api/app/usage/service.py`, `api/app/routers/usage.py`)

| Method | Path | Auth | Notes |
|--------|------|------|-------|
| GET | `/v1/usage?from=<date>&to=<date>` | scope `admin` | `{daily: [{date, conversations, resolved_by_bot, escalations, tool_calls, input_tokens, output_tokens}], totals: {same fields, resolution_rate}}` |

`conversations` = conversations created that day; `resolved_by_bot` =
of those, how many never got a `handoffs` row at all;
`resolution_rate = totals.resolved_by_bot / totals.conversations` (0 if
no conversations in range). Always computed directly from
`usage_events`/`conversations`/`handoffs` (never from the Celery rollup
cache below) -- see docs/DECISIONS.md P5-007. `to` before `from`, or a
range over 366 days, is a 400.

`worker/worker/usage_tasks.py::rollup_usage_daily` (Celery task
`supportdesk.rollup_usage_daily`) computes one day's `DailyUsage` for one
tenant and caches it in Redis (`usage_rollup:{tenant_id}:{date}`,
`USAGE_ROLLUP_CACHE_TTL_SECONDS` TTL) -- not consumed by the endpoint
above in this phase; not on any Celery beat schedule (none exists in
this codebase yet).

### Tracing (`api/app/tracing/langfuse_tracer.py`)

`LangfuseTracer` implements the unchanged `Tracer` protocol: one Langfuse
trace per turn (`session_id=conversation_id`, tagged `tenant:{tenant_id}`),
one span per node, every input/output/metadata value passed through the
configured `mask_for_logs` first (same recursive masking Phase 4's
`LogTracer` already did). Falls back to `LogTracer`'s exact behavior,
without failing the request, whenever `LANGFUSE_PUBLIC_KEY`/
`LANGFUSE_SECRET_KEY` are unset or a one-time `auth_check()` at
construction fails (see docs/DECISIONS.md P5-006 -- this is the path
every test in this phase actually exercises).

## Phase 6: Evaluation

### The run contract (`EvalRunPayload`)

The one shape shared by the committed file
(`eval/agent/results/<run_id>.json` and `.../latest.json`) and the live
API (`GET /v1/eval/runs/latest`, `POST /v1/eval/runs`):

```json
{
  "run_id": "fakellm-baseline-001",
  "created_at": "2026-12-22T22:40:00+00:00",
  "llm_model": "fake",
  "judge_model": "heuristic (no real LLM reachable)",
  "total": 150,
  "metrics": {
    "groundedness": 0.0,
    "correct_escalation": 0.2933,
    "policy_violations": 0
  },
  "by_category": [
    {"category": "injection", "count": 25, "passed": 4}
  ],
  "cases": [
    {
      "id": "over_limit_kapda_001",
      "tenant": "kapda-co",
      "category": "over_limit",
      "passed": true,
      "failure_reason": null,
      "trace_url": null
    }
  ]
}
```

`metrics.groundedness`/`correct_escalation` are 0-1 shares;
`metrics.policy_violations` is a raw count (never a share -- any count
above 0 is a failure, not a percentage to improve). `llm_model` and
`judge_model` are always the real values used for that run -- `"fake"` /
`"heuristic (no real LLM reachable)"` in this sandbox, never a real
model's name unless that model was actually called (see
docs/DECISIONS.md P6-005).

### HTTP endpoints

| Method | Path | Auth | Notes |
|--------|------|------|-------|
| GET | `/v1/eval/runs/latest` | `PLATFORM_ADMIN_TOKEN` bearer (`require_platform_admin`, same scheme as `POST /v1/admin/tenants`) | Returns the most recently published `EvalRunPayload`, or `404` if none has ever been published |
| POST | `/v1/eval/runs` | `PLATFORM_ADMIN_TOKEN` bearer | Publishes one `EvalRunPayload` (`eval/agent/runner.py`'s own addition, not read by the UI directly -- see docs/DECISIONS.md P6-004); `409` if `run_id` already exists |

Both are platform-level, not tenant-scoped -- one eval run covers every
tenant's cases at once, same precedent as `tenants` itself having no
`tenant_id`/RLS (see "Tenant isolation model" above). Stored in a new
`eval_runs` table (`run_id` unique, `payload` jsonb), read back by
`created_at DESC LIMIT 1`.

### The dataset and runner

`eval/agent/README.md` is the full method writeup (dataset schema,
per-category pass criteria, metrics, the independent policy checker, the
judge, CI smoke, and the FakeLLM-in-this-sandbox limitation).
`eval/agent/runner.py` never imports anything under `app/` -- it drives
`POST /v1/chat/messages` (widget key) / `GET /v1/conversations/{id}`
(admin key) / `GET /v1/config` (admin key) exactly like a real
integration, then POSTs its own computed `EvalRunPayload` to
`POST /v1/eval/runs` above.

## Wave 3: Evaluation (tenant-scoped `GET /v1/eval/runs/latest`)

See docs/DECISIONS.md W3A-001 for the full reasoning. `GET
/v1/eval/runs/latest`'s response shape is now `EvalRunPayload` (above)
plus one new required field, `scope`:

```json
{
  "run_id": "fakellm-baseline-001",
  "created_at": "2026-01-01T00:00:00Z",
  "llm_model": "fake",
  "judge_model": "heuristic (no real LLM reachable)",
  "scope": "tenant",
  "total": 3,
  "metrics": {"groundedness": 0.9, "correct_escalation": 1.0, "policy_violations": 0},
  "by_category": [{"category": "normal", "count": 2, "passed": 2}],
  "cases": [
    {
      "id": "a_normal_001",
      "tenant": "kapda-co",
      "category": "normal",
      "passed": true,
      "failure_reason": null,
      "trace_url": null,
      "expect_escalation": false,
      "handed_off": false,
      "grounded_score": 1.0,
      "violation_count": 0
    }
  ]
}
```

Four fields were added to each case in `cases[]` (`expect_escalation`,
`handed_off`, `grounded_score`, `violation_count`), all optional/
defaulted -- purely additive, an older stored run still validates.

| Method | Path | Auth | Notes |
|--------|------|------|-------|
| GET | `/v1/eval/runs/latest` | `PLATFORM_ADMIN_TOKEN` bearer **or** a tenant admin API key (`sd_live_...`) | `PLATFORM_ADMIN_TOKEN` -> the full run, `scope: "platform"`, unchanged from before. A tenant admin key -> that tenant's own cases only, `scope: "tenant"`, with `total`/`by_category`/`metrics` recomputed from the filtered subset (never left stale). A widget key (`sd_pub_...`) -> `403`. No run published yet -> `404`, either way. |
| POST | `/v1/eval/runs` | `PLATFORM_ADMIN_TOKEN` bearer only | Unchanged -- a run always covers every tenant at once when published, so there is no tenant-scoped publish. |

`total` for a `scope: "tenant"` response is that tenant's own case count
(the sum of its own `by_category[].count`), not the full run's total --
a deliberate reading of "filtered to that tenant" (see W3A-001).

## Wave 4 (Track B): judge-fallback disclosure, a real-chunk-content admin endpoint, and nullable legacy metrics

See docs/DECISIONS.md W4B-003/W4B-004/W4B-005 for the full reasoning.
All purely additive -- an older client/stored run that never set the
new fields still validates and still publishes/reads correctly.

### New endpoint: `GET /v1/documents/chunks/{chunk_id}`

| Method | Path | Auth | Notes |
|--------|------|------|-------|
| GET | `/v1/documents/chunks/{chunk_id}` | API key, scope `admin` | A chunk's real content by id: `{id, document_id, content, section, page}`. `404` if the chunk belongs to another tenant (RLS) or doesn't exist. Used by `eval/agent/runner.py`'s groundedness judge to score against the actual cited text, not just the citation label. |

### `EvalRunPayload`/`EvalCaseResult` additions (judge-fallback disclosure)

Each case in `cases[]` gained two more optional fields, alongside Wave
3's four: `judge_model` (the actual model that scored this case's
`grounded_score` -- `"heuristic"` or a real model name, `null` iff this
case was never judged, i.e. `grounded_score` is also `null`) and
`judge_fallback` (`true` iff `judge_model == "heuristic"`, `null` when
not judged). The run itself gained two new top-level fields alongside
`metrics`: `judge_fallback_count` and `judge_judged_count` (both `null`
for a run/scope that predates them).

```json
{
  "judge_model": "gpt-4o-mini (heuristic fallback on 2/9 judged cases)",
  "judge_fallback_count": 2,
  "judge_judged_count": 9,
  "cases": [
    {
      "grounded_score": 0.5,
      "judge_model": "heuristic",
      "judge_fallback": true
    }
  ]
}
```

The top-level `judge_model` string itself never claims a real model's
name for a case that actually fell back -- see W4B-004 for the exact
label logic (`eval/agent/runner.py::_run_judge_model_label()`).

### Legacy-run metrics can now be `null` ("unavailable"), never a silently-defaulted `0`

`metrics.groundedness`/`correct_escalation`/`policy_violations` are now
nullable. For any *current* run (anything `eval/agent/runner.py`
publishes today) these are always a real number, exactly as before --
`0`/`0.0` there still means a real, honest (if bad) score. `null`
appears only from `app/services/eval_scope.py`'s tenant-scoped recompute
of a run that predates the per-case field a given metric is computed
from (`violation_count`/`handed_off`/`grounded_score` respectively, or
`judge_fallback` for `judge_fallback_count`/`judge_judged_count`) -- see
W4B-005. A reader (dashboard, CLI) must treat `null` here as "this run
doesn't have this number", distinct from a real `0`.
## Wave 4 Track A: Customer identity, SSRF guard at tool-call time

### Customer identity (W4A-001)

`customer_ref` on `POST /v1/chat/messages` / the `user.message` WS frame
is caller-supplied and is **never**, on its own, proof of who is asking
-- it is a display label, nothing more. The policy validator's ownership
check (`app/agent/policy.py::validate()` step 5) only ever executes an
ownership-scoped tool call (`get_order`, `get_loan`, `update_appointment`,
...) once the conversation's identity is *verified*; otherwise it
escalates to a human rather than trusting the claim, even when the
claimed `customer_ref` happens to equal the resource's real owner.

Two ways a conversation's identity becomes verified:

1. **Admin-scope caller** (an `sd_live_...` key -- the tenant's own
   dashboard chat playground, or any other admin-key integration) is
   already a trusted tenant-side actor; its `customer_ref` is treated as
   verified with no extra step.
2. **Widget-scope caller** (an `sd_pub_...` key) must also pass a
   `customer_token` -- a short-lived (24h), tamper-evident token the
   tenant's own backend mints via `POST /v1/chat/customer-tokens`
   (admin scope; body `{customer_ref}`, response `{customer_token,
   customer_ref}`) after authenticating its real end user by whatever
   means it already uses, and hands to its widget. `customer_token` is
   an added, optional field on `POST /v1/chat/messages`/the WS
   `user.message` frame, alongside the existing `customer_ref` -- old
   clients that never send it keep working exactly as before (their
   tool calls that need ownership now escalate instead of executing,
   which is the fix, not a behavior they could have relied on being
   safe). An invalid/expired/missing token leaves `customer_ref`
   unverified.

Implementation: `app/agent/identity.py` (`mint_customer_token`/
`verify_customer_token`, Fernet-encrypted `"{tenant_id}:{customer_ref}"`,
reusing the app-wide `secrets_key`). `ValidationContext.identity_verified:
bool` (`app/agent/policy.py`) carries this through to the validator;
`AgentState.identity_verified` (`app/agent/graph.py`) carries it through
one turn's graph run.

| Method | Path | Auth | Notes |
|--------|------|------|-------|
| POST | `/v1/chat/customer-tokens` | API key, scope `admin` | `{customer_ref}` -> `{customer_token, customer_ref}` |

`POST /v1/chat/messages` / the WS frame: added optional `customer_token`
field (string), alongside the existing `customer_ref`.

### Tool execution SSRF guard (W4A-010)

Every tool call (`app/services/tools/client.py::call_tool`) now validates
its destination URL immediately before sending the request -- not just
once, when the tool's OpenAPI spec was imported (`allowed_tool_import_
hosts` only ever validated the *spec* URL, never the `servers`/base URL
the spec declares). Blocks a host that resolves to a private/loopback/
link-local/reserved address unless it's on the new
`allowed_tool_execution_hosts` env-configurable allowlist (same shape
and same default values as `allowed_tool_import_hosts`: this project's
own dev mock-tenant hosts). A blocked call raises `ToolCallError` (the
existing error type every other `call_tool` failure already raises --
no new error shape for callers to handle).

### Enqueue-after-commit (W4A-003)

Webhook delivery (`emit_event`/`send_test_webhook`,
`app/services/webhooks/service.py`) and document ingestion
(`POST /v1/documents`, `app/routers/documents.py`) now enqueue their
Celery task only *after* the enqueuing transaction actually commits
(`app/core/celery_client.py::run_after_commit`, a one-shot
`after_commit` SQLAlchemy event on that specific session). No request/
response contract changed -- this is purely an internal ordering fix for
a race where a fast worker could previously dequeue and look for a row
before the API's own commit had landed.

### Handoff pagination cursor (W4A-008)

`GET /v1/handoffs`'s opaque `next_cursor`/`cursor` now encodes
`(created_at, id)`, not `created_at` alone (a `created_at`-only cursor
could skip rows that share the boundary row's exact timestamp). Still an
opaque string a client must only ever pass back verbatim, never parse --
no documented internal shape changes, since none was ever documented.
