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
