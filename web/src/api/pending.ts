/**
 * Hand-typed request/response shapes for endpoints that didn't exist on
 * `phase-0` yet (Phase 1 retrieval, Phase 2 config/tools/webhooks,
 * Phase 4/5 conversations/handoffs/usage/chat-ws, Phase 6 eval). These
 * are typed from the contract given in prompts/phase-3-frontend-prompt.md
 * (and, for eval, prompts/phase-ui-product-prompt.md) *exactly* -- no
 * extra fields invented. Where the contract was ambiguous, the
 * assumption is marked `// PENDING` and recorded in docs/DECISIONS.md.
 *
 * Once a group's real backend merges, its MSW handler group can simply
 * be switched off (`VITE_USE_MOCKS_<GROUP>=false`) -- per docs/DECISIONS.md
 * P3-007, every group that has gone real so far (RETRIEVAL, CONFIG,
 * TOOLS, WEBHOOKS, CONVERSATIONS, USAGE, HANDOFFS, EVAL) kept its hook on
 * `pendingRequest` and the hand-typed shape below rather than switching
 * to a generated `schema.d.ts` type: the shapes here were already typed
 * to match the real contract exactly, `pendingRequest` works unchanged
 * against the real API or MSW, and `schema.d.ts`'s `openapi-fetch` client
 * (`@/api/client`) is reserved for the original Phase 0 endpoints
 * (health, api-keys, me).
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
// Phase 4: conversations (real contract -- see docs/CONTRACTS.md "Phase 4:
// Agent core" and docs/ARCHITECTURE.md "Confirming the Phase 1-3
// integration points"). Replaces the placeholder shapes Phase 3 guessed
// at before this backend existed.
// ---------------------------------------------------------------------------

/** The real `conversations.status` enum -- not the `open`/`escalated`/
 * `resolved` placeholder Phase 3 guessed at. */
export type ConversationStatus = 'bot' | 'handoff' | 'closed'
export type Verdict = 'allow' | 'deny' | 'escalate'
export type MessageRole = 'user' | 'assistant' | 'human_agent' | 'system'

export interface Citation {
  chunk_id: string
  document_id: string
  label: string
}

/** Mirrors `app/contracts/models.py::ActionRecord` exactly. No `id`: use
 * the array index as the React key (`ActionRecord` has none of its own). */
export interface ActionCall {
  tool_name: string
  args: Record<string, unknown>
  verdict: Verdict
  reason: string
  result_summary: string | null
  executed: boolean
}

export type AgentStep =
  | 'guard' | 'route' | 'retrieve' | 'plan' | 'validate' | 'tool' | 'respond' | 'handoff'
export type AgentStepStatus = 'started' | 'done' | 'failed'

/** Mirrors `app/contracts/models.py::AgentEvent`. */
export interface AgentEvent {
  step: AgentStep
  status: AgentStepStatus
  detail: Record<string, unknown>
  ts: string
}

export interface ConversationMessage {
  id: string
  role: MessageRole
  content: string
  citations: Citation[]
  actions: ActionCall[]
  created_at: string
  steps: AgentEvent[]
}

export interface ConversationSummary {
  id: string
  customer_ref: string | null
  customer_label: string
  status: ConversationStatus
  channel: string
  last_message_preview: string | null
  last_message_at: string | null
  created_at: string
  updated_at: string
}

export interface ConversationListResponse {
  conversations: ConversationSummary[]
  next_cursor: string | null
}

export interface ConversationDetail {
  conversation: ConversationSummary
  messages: ConversationMessage[]
  actions: (ActionCall & { id: string; created_at: string })[]
}

// ---------------------------------------------------------------------------
// Phase 5: handoffs -- matches the merged `api/app/routers/handoffs.py`
// contract exactly (`HandoffOut`/`HandoffListResponse`/`ClaimRequest`/
// `ReplyRequest`/`ReplyResponse`/`ResolveRequest`), not the Phase 3 guess
// embedded on `ConversationSummary.handoff` that preceded it.
// ---------------------------------------------------------------------------

export type HandoffStatus = 'open' | 'claimed' | 'resolved'

export interface HandoffItem {
  id: string
  conversation_id: string
  reason: string
  confidence: number | null
  summary: string | null
  status: HandoffStatus
  assigned_to: string | null
  created_at: string
  claimed_at: string | null
  resolved_at: string | null
  customer_ref: string | null
  last_message_preview: string | null
}

export interface HandoffListResponse {
  items: HandoffItem[]
  next_cursor: string | null
}

export interface HandoffClaimRequest {
  agent_name: string
}

export interface HandoffReplyRequest {
  content: string
}

export interface HandoffReplyResponse {
  id: string
  conversation_id: string
  role: string
  content: string
  created_at: string
}

export interface HandoffResolveRequest {
  hand_back_to_bot: boolean
}

/** Mirrors the payloads `app/handoff/service.py` publishes onto
 * `handoffs_channel_for(tenant_id)`, relayed verbatim by `WS
 * /v1/handoffs/ws` (`app/routers/handoffs.py::handoffs_ws`). */
export type HandoffWSEvent =
  | { type: 'handoff.created'; handoff: HandoffItem }
  | { type: 'handoff.updated'; handoff: HandoffItem }
  | { type: 'conversation.message'; conversation_id: string; message: ConversationMessage }

// ---------------------------------------------------------------------------
// Phase 4/5: usage -- matches the merged `UsageSummary`/`DailyUsage`/
// `UsageTotals` schemas exactly. There is no `recent_escalations` field on
// the real response (the Phase 3 guess invented one): the dashboard gets
// "recent escalations" from `GET /v1/handoffs?status=open` instead.
// ---------------------------------------------------------------------------

export interface UsageDailyPoint {
  date: string
  conversations: number
  resolved_by_bot: number
  escalations: number
  tool_calls: number
  input_tokens: number
  output_tokens: number
}

export interface UsageTotals {
  conversations: number
  resolved_by_bot: number
  escalations: number
  tool_calls: number
  input_tokens: number
  output_tokens: number
  resolution_rate: number
}

export interface UsageResponse {
  totals: UsageTotals
  daily: UsageDailyPoint[]
}

// ---------------------------------------------------------------------------
// Phase 6: eval results -- matches the merged `GET /v1/eval/runs/latest`
// contract exactly (`api/app/schemas/eval.py::EvalRunPayload`), which was
// already shaped identically to the Phase 3 guess below, so no field
// changes were needed once Phase 6 merged.
// ---------------------------------------------------------------------------

export interface EvalCategoryResult {
  category: string
  count: number
  passed: number
}

export interface EvalCase {
  id: string
  tenant: string
  category: string
  passed: boolean
  failure_reason: string | null
  trace_url: string | null
}

/** `scope` is Wave 3 (W3B-007): Track A (backend cleanup) is adding a
 * tenant-scoped eval endpoint shape in parallel -- not merged into
 * `integration` yet while this was built, so this field is MSW-mocked
 * (see `mocks/handlers/eval.ts`) against a guessed-but-documented shape
 * (`"tenant"` for the signed-in tenant's own run, `"platform"` for the
 * cross-tenant aggregate) pending the real contract. Swap off
 * `VITE_USE_MOCKS_EVAL=false` once Track A's endpoint has merged and its
 * actual field name/values are confirmed -- see docs/DECISIONS.md
 * W3B-007 and the PR's "PENDING items". */
export interface EvalRun {
  run_id: string
  created_at: string
  llm_model: string
  judge_model: string
  total: number
  scope: 'tenant' | 'platform'
  metrics: {
    groundedness: number
    correct_escalation: number
    policy_violations: number
  }
  by_category: EvalCategoryResult[]
  cases: EvalCase[]
}

// ---------------------------------------------------------------------------
// Phase 4: chat WebSocket contract -- mirrors api/app/agent/ws_messages.py
// exactly (see docs/CONTRACTS.md "WebSocket wire protocol"), replacing the
// `client_message`/`agent_token`/`agent_message`/`handoff`/`error` shape
// Phase 3 guessed at before this backend existed.
// ---------------------------------------------------------------------------

/** Mirrors `app/contracts/models.py::TurnResult`. */
export interface TurnResult {
  conversation_id: string
  message_id: string
  text: string
  citations: Citation[]
  actions: ActionCall[]
  handed_off: boolean
  handoff_reason: string | null
  confidence: number
  grounding_score: number | null
  steps: AgentEvent[]
  trace_url: string | null
}

export interface WSUserMessage {
  type: 'user.message'
  text: string
  client_msg_id: string
}

export interface WSAgentStep {
  type: 'agent.step'
  event: AgentEvent
}

export interface WSMessageDelta {
  type: 'message.delta'
  text: string
}

export interface WSMessageFinal {
  type: 'message.final'
  result: TurnResult
}

export interface WSHandoffStarted {
  type: 'handoff.started'
  reason: string
}

export interface WSHumanMessage {
  type: 'human.message'
  text: string
  agent_name: string
}

export interface WSHandoffEnded {
  type: 'handoff.ended'
}

export interface WSError {
  type: 'error'
  code: string
  message: string
}

export type ServerWSMessage =
  | WSAgentStep
  | WSMessageDelta
  | WSMessageFinal
  | WSHandoffStarted
  | WSHumanMessage
  | WSHandoffEnded
  | WSError

export type WSMessage = WSUserMessage | ServerWSMessage
