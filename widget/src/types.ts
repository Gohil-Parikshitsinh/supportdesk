/**
 * Minimal mirror of the WebSocket chat contract from
 * api/app/schemas/contracts.py / web/src/api/pending.ts. Duplicated
 * rather than imported: the widget is a standalone zero-dependency
 * package (see docs/DECISIONS.md P3-008) and must not pull in anything
 * from web/.
 */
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
  verdict: 'allow' | 'deny' | 'escalate'
  reason: string
}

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

export interface ChatMessage {
  id: string
  role: 'customer' | 'bot'
  content: string
  citations: Citation[]
}
