/**
 * Hand-typed request/response shapes for endpoints that don't exist on
 * `phase-0` yet (Phase 1 retrieval, Phase 2 config/tools/webhooks,
 * Phase 4/5 conversations/handoffs/usage/chat-ws). These are typed from
 * the contract given in prompts/phase-3-frontend-prompt.md *exactly* --
 * no extra fields invented. Where the contract was ambiguous, the
 * assumption is marked `// PENDING` and recorded in docs/DECISIONS.md.
 *
 * Once a group's real backend merges, swap its MSW handler group off
 * (`VITE_USE_MOCKS_<GROUP>=false`) and point its hook at a generated
 * `schema.d.ts` type instead of the matching type below.
 */

// ---------------------------------------------------------------------------
// Phase 1: retrieval
// ---------------------------------------------------------------------------

export type DocumentStatus = 'uploaded' | 'processing' | 'ready' | 'failed'

export interface DocumentSummary {
  id: string
  filename: string
  status: DocumentStatus
  /** PENDING: not in the literal contract line, but every table/detail
   * view needs *something* to show besides filename+status; kept minimal. */
  size_bytes: number
  pages: number | null
  chunk_count: number | null
  error: string | null
  created_at: string
}

export interface DocumentCreatedResponse {
  id: string
  filename: string
  status: DocumentStatus
}

export interface RetrievalSearchRequest {
  query: string
  top_k?: number
  rerank_top_n?: number
}

/** Matches the real `RetrievedChunkOut` shape from the merged Phase 1
 * endpoint exactly (see docs/CONTRACTS.md "Phase 1: Retrieval" and
 * docs/COORDINATION.md) -- a nested citation object `{chunk_id,
 * document_id, label}`, not a flat `citation_label` string. This was a
 * genuine mismatch against the originally-given pending contract
 * (written before Phase 1 existed), caught and fixed during
 * Phase 1-3 integration. */
export interface RetrievalResultCitation {
  chunk_id: string
  document_id: string
  label: string
}

export interface RetrievalResult {
  chunk_id: string
  document_id: string
  filename: string
  section: string | null
  page: number | null
  content: string
  lexical_rank: number | null
  vector_rank: number | null
  rrf_score: number
  rerank_score: number | null
  citation: RetrievalResultCitation
}

export interface RetrievalSearchResponse {
  results: RetrievalResult[]
}

// ---------------------------------------------------------------------------
// Phase 2: config
// ---------------------------------------------------------------------------

export interface ConfigValidationError {
  path: string
  line: number
  message: string
}

export interface ConfigValidateRequest {
  yaml_text: string
}

export interface ConfigValidateResponse {
  valid: boolean
  errors: ConfigValidationError[]
  warnings: ConfigValidationError[]
}

export interface ConfigVersion {
  version: number
  yaml_text: string
  created_at: string
  activated_at: string | null
  /** PENDING: assumed so the version list can show "who/why" at a glance. */
  note: string | null
}

export interface ConfigCreateRequest {
  yaml_text: string
  note?: string
}

export interface ActiveConfigResponse {
  version: number
  yaml_text: string
  activated_at: string | null
}

// ---------------------------------------------------------------------------
// Phase 2: tools
// ---------------------------------------------------------------------------

export interface ToolImportRequest {
  spec_text?: string
  url?: string
}

export interface ToolImportReport {
  added: string[]
  changed: string[]
  removed: string[]
  skipped: { name: string; reason: string }[]
}

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'

export interface ToolSummary {
  id: string
  name: string
  method: HttpMethod
  path: string
  description: string
  enabled: boolean
  /** PENDING: assumed -- tenant needs to see raw JSON schema somewhere. */
  parameters_schema: Record<string, unknown>
  has_secret: boolean
  secret_set_at: string | null
}

export interface ToolPatchRequest {
  enabled?: boolean
  description?: string
}

export interface ToolSecretRequest {
  value: string
}

// ---------------------------------------------------------------------------
// Phase 2: webhooks
// ---------------------------------------------------------------------------

export type WebhookEvent =
  | 'conversation.escalated'
  | 'action.executed'
  | 'conversation.closed'

export interface WebhookEndpoint {
  id: string
  url: string
  events: WebhookEvent[]
  enabled: boolean
  created_at: string
  /** PENDING: shown once at creation only; never returned again afterwards. */
  signing_secret: string | null
}

export interface WebhookCreateRequest {
  url: string
  events: WebhookEvent[]
}

export interface WebhookUpdateRequest {
  url?: string
  events?: WebhookEvent[]
  enabled?: boolean
}

export type WebhookDeliveryStatus = 'pending' | 'succeeded' | 'failed'

export interface WebhookDelivery {
  id: string
  event: WebhookEvent
  status: WebhookDeliveryStatus
  attempts: number
  last_error: string | null
  created_at: string
  delivered_at: string | null
}

// ---------------------------------------------------------------------------
// Phase 4/5: conversations & handoffs
// ---------------------------------------------------------------------------

export type ConversationStatus = 'open' | 'escalated' | 'resolved'
export type Verdict = 'allow' | 'deny' | 'escalate'

export interface Citation {
  chunk_id: string
  document_id: string
  section: string | null
  page: number | null
  citation_label: string
}

export interface ActionCall {
  id: string
  tool_name: string
  verdict: Verdict
  reason: string
  arguments: Record<string, unknown>
  result: Record<string, unknown> | null
}

export interface ConversationMessage {
  id: string
  role: 'customer' | 'bot' | 'agent'
  content: string
  citations: Citation[]
  actions: ActionCall[]
  created_at: string
}

/** PENDING (see docs/DECISIONS.md P3-010): the contract lists
 * `/v1/handoffs/{id}/*` actions but not a dedicated list endpoint, so a
 * handoff is modelled as embedded on its conversation, and the handoff
 * inbox is `GET /v1/conversations?status=escalated`. */
export interface Handoff {
  id: string
  reason: string
  confidence: number
  claimed_by: string | null
  created_at: string
}

export interface ConversationSummary {
  id: string
  customer_label: string
  status: ConversationStatus
  last_message_preview: string
  last_message_at: string
  handoff: Handoff | null
}

export interface ConversationDetail extends ConversationSummary {
  messages: ConversationMessage[]
}

export interface HandoffReplyRequest {
  content: string
}

export interface HandoffResolveRequest {
  hand_back_to_bot: boolean
}

// ---------------------------------------------------------------------------
// Phase 4/5: usage
// ---------------------------------------------------------------------------

export interface UsageDailyPoint {
  date: string
  conversations: number
  resolved_by_bot: number
  escalations: number
  tool_calls: number
}

export interface UsageResponse {
  from: string
  to: string
  totals: {
    conversations: number
    resolution_rate: number
    escalations: number
    tool_calls: number
  }
  daily: UsageDailyPoint[]
  recent_escalations: ConversationSummary[]
}

// ---------------------------------------------------------------------------
// Phase 4/5: chat WebSocket contract (mirrors api/app/schemas/contracts.py)
// ---------------------------------------------------------------------------

export interface WSClientMessage {
  type: 'client_message'
  conversation_id: string
  content: string
}

export interface WSAgentToken {
  type: 'agent_token'
  conversation_id: string
  token: string
}

export interface WSAgentMessage {
  type: 'agent_message'
  conversation_id: string
  message_id: string
  content: string
  citations: Citation[]
  actions: ActionCall[]
}

export interface WSHandoff {
  type: 'handoff'
  conversation_id: string
  reason: string
  confidence: number
}

export interface WSError {
  type: 'error'
  conversation_id: string | null
  code: string
  message: string
}

export type WSMessage = WSClientMessage | WSAgentToken | WSAgentMessage | WSHandoff | WSError
