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
