/**
 * Minimal mirror of the real WebSocket chat contract
 * (api/app/agent/ws_messages.py / web/src/api/pending.ts). Duplicated
 * rather than imported: the widget is a standalone zero-dependency
 * package (see docs/DECISIONS.md P3-008) and must not pull in anything
 * from web/.
 */
export interface Citation {
  chunk_id: string
  document_id: string
  label: string
}

export type Verdict = 'allow' | 'deny' | 'escalate'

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

export interface AgentEvent {
  step: AgentStep
  status: 'started' | 'done' | 'failed'
  detail: Record<string, unknown>
  ts: string
}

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

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  citations: Citation[]
}
