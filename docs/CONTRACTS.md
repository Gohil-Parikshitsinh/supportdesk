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
