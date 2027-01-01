import * as React from 'react'

import type { ActionCall, AgentEvent, Citation, ServerWSMessage } from '@/api/pending'
import { authHeader } from '@/api/client'
import { mocksEnabledFor } from '@/lib/mockFlags'
import { MockChatSocket, type ChatSocketLike } from '@/lib/mockChatSocket'
import { resolveWsBaseUrl } from '@/lib/apiBase'

export interface PlaygroundMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  citations: Citation[]
  actions: ActionCall[]
  steps: AgentEvent[]
  streaming?: boolean
}

interface ChatSocketState {
  status: 'connecting' | 'open' | 'closed'
  messages: PlaygroundMessage[]
  handoff: { reason: string } | null
  sendMessage: (content: string) => void
}

function createSocket(conversationId: string | undefined): ChatSocketLike {
  if (mocksEnabledFor('CONVERSATIONS')) return new MockChatSocket()
  // W4C-001: resolve against window.location.origin (as ws:/wss:) when
  // the configured base is empty/unset, rather than throwing on
  // `new URL(path, '')`.
  const wsUrl = new URL('/v1/chat/ws', resolveWsBaseUrl())
  if (conversationId) wsUrl.searchParams.set('conversation_id', conversationId)
  const token = authHeader().Authorization
  if (token) wsUrl.searchParams.set('key', token.replace('Bearer ', ''))
  return new WebSocket(wsUrl) as unknown as ChatSocketLike
}

let clientMsgCounter = 0
function nextClientMsgId(): string {
  clientMsgCounter += 1
  return `playground-${Date.now()}-${clientMsgCounter.toString(36)}`
}

/** Drives the real `/v1/chat/ws` contract (see docs/CONTRACTS.md
 * "WebSocket wire protocol"): `agent.step` events accumulate onto the
 * in-flight assistant bubble's `steps` (the step timeline),
 * `message.delta` appends streamed text, and `message.final` replaces
 * the bubble with the authoritative `TurnResult`. `conversationId` starts
 * `undefined` (a fresh conversation) and is learned from the first
 * turn's result. */
export function useChatSocket(initialConversationId?: string): ChatSocketState {
  const [status, setStatus] = React.useState<ChatSocketState['status']>('connecting')
  const [messages, setMessages] = React.useState<PlaygroundMessage[]>([])
  const [handoff, setHandoff] = React.useState<ChatSocketState['handoff']>(null)
  const socketRef = React.useRef<ChatSocketLike | null>(null)
  const conversationIdRef = React.useRef(initialConversationId)
  const streamingIdRef = React.useRef<string | null>(null)

  React.useEffect(() => {
    const socket = createSocket(conversationIdRef.current)
    socketRef.current = socket

    function handleOpen() {
      setStatus('open')
    }

    function ensureStreamingBubble(): string {
      if (streamingIdRef.current) return streamingIdRef.current
      const id = `streaming-${Date.now()}`
      streamingIdRef.current = id
      setMessages((prev) => [
        ...prev,
        { id, role: 'assistant', content: '', citations: [], actions: [], steps: [], streaming: true },
      ])
      return id
    }

    function handleMessage(event: Event) {
      const messageEvent = event as MessageEvent<string>
      const parsed = JSON.parse(messageEvent.data) as ServerWSMessage | { type: 'ping' }

      if (parsed.type === 'ping') return

      if (parsed.type === 'agent.step') {
        const id = ensureStreamingBubble()
        setMessages((prev) =>
          prev.map((m) => (m.id === id ? { ...m, steps: [...m.steps, parsed.event] } : m)),
        )
      } else if (parsed.type === 'message.delta') {
        const id = ensureStreamingBubble()
        setMessages((prev) =>
          prev.map((m) => (m.id === id ? { ...m, content: m.content + parsed.text } : m)),
        )
      } else if (parsed.type === 'message.final') {
        const result = parsed.result
        conversationIdRef.current = result.conversation_id
        // FIX-003: capture the streaming id *before* clearing the ref below.
        // `setMessages` only schedules this updater -- React runs it later,
        // after this handler has already returned and `streamingIdRef.current`
        // has been reset to null, so reading the ref live inside the updater
        // filtered out nothing (every id !== null) and left the streaming
        // bubble duplicated alongside the final one.
        const streamingId = streamingIdRef.current
        setMessages((prev) => {
          const withoutStreaming = prev.filter((m) => m.id !== streamingId)
          return [
            ...withoutStreaming,
            {
              id: result.message_id,
              role: 'assistant',
              content: result.text,
              citations: result.citations,
              actions: result.actions,
              steps: result.steps,
            },
          ]
        })
        streamingIdRef.current = null
      } else if (parsed.type === 'handoff.started') {
        setHandoff({ reason: parsed.reason })
      } else if (parsed.type === 'error') {
        setMessages((prev) => [
          ...prev,
          {
            id: `error-${Date.now()}`,
            role: 'assistant',
            content: `Error: ${parsed.message}`,
            citations: [],
            actions: [],
            steps: [],
          },
        ])
      }
    }

    function handleClose() {
      setStatus('closed')
    }

    socket.addEventListener('open', handleOpen)
    socket.addEventListener('message', handleMessage)
    socket.addEventListener('close', handleClose)

    return () => {
      socket.removeEventListener('open', handleOpen)
      socket.removeEventListener('message', handleMessage)
      socket.removeEventListener('close', handleClose)
      socket.close()
    }
  }, [])

  const sendMessage = React.useCallback((content: string) => {
    if (!content.trim() || !socketRef.current) return
    setMessages((prev) => [
      ...prev,
      { id: `user-${Date.now()}`, role: 'user', content, citations: [], actions: [], steps: [] },
    ])
    socketRef.current.send(
      JSON.stringify({ type: 'user.message', text: content, client_msg_id: nextClientMsgId() }),
    )
  }, [])

  return { status, messages, handoff, sendMessage }
}
