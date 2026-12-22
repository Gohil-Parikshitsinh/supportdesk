import * as React from 'react'

import type { ActionCall, Citation, WSMessage } from '@/api/pending'
import { authHeader } from '@/api/client'
import { mocksEnabledFor } from '@/lib/mockFlags'
import { MockChatSocket, type ChatSocketLike } from '@/lib/mockChatSocket'

export interface PlaygroundMessage {
  id: string
  role: 'customer' | 'bot'
  content: string
  citations: Citation[]
  actions: ActionCall[]
  streaming?: boolean
}

interface ChatSocketState {
  status: 'connecting' | 'open' | 'closed'
  messages: PlaygroundMessage[]
  handoff: { reason: string; confidence: number } | null
  sendMessage: (content: string) => void
}

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

function createSocket(conversationId: string): ChatSocketLike {
  if (mocksEnabledFor('CONVERSATIONS')) return new MockChatSocket()
  const wsUrl = new URL('/v1/chat/ws', API_BASE_URL.replace(/^http/, 'ws'))
  wsUrl.searchParams.set('conversation_id', conversationId)
  const token = authHeader().Authorization
  if (token) wsUrl.searchParams.set('token', token.replace('Bearer ', ''))
  return new WebSocket(wsUrl) as unknown as ChatSocketLike
}

export function useChatSocket(conversationId: string): ChatSocketState {
  const [status, setStatus] = React.useState<ChatSocketState['status']>('connecting')
  const [messages, setMessages] = React.useState<PlaygroundMessage[]>([])
  const [handoff, setHandoff] = React.useState<ChatSocketState['handoff']>(null)
  const socketRef = React.useRef<ChatSocketLike | null>(null)
  const streamingIdRef = React.useRef<string | null>(null)

  React.useEffect(() => {
    const socket = createSocket(conversationId)
    socketRef.current = socket

    function handleOpen() {
      setStatus('open')
    }

    function handleMessage(event: Event) {
      const messageEvent = event as MessageEvent<string>
      const parsed = JSON.parse(messageEvent.data) as WSMessage

      if (parsed.type === 'agent_token') {
        setMessages((prev) => {
          if (streamingIdRef.current) {
            return prev.map((m) =>
              m.id === streamingIdRef.current ? { ...m, content: m.content + parsed.token } : m,
            )
          }
          const id = `streaming-${Date.now()}`
          streamingIdRef.current = id
          return [...prev, { id, role: 'bot', content: parsed.token, citations: [], actions: [], streaming: true }]
        })
      } else if (parsed.type === 'agent_message') {
        setMessages((prev) => {
          const withoutStreaming = prev.filter((m) => m.id !== streamingIdRef.current)
          streamingIdRef.current = null
          return [
            ...withoutStreaming,
            {
              id: parsed.message_id,
              role: 'bot',
              content: parsed.content,
              citations: parsed.citations,
              actions: parsed.actions,
            },
          ]
        })
      } else if (parsed.type === 'handoff') {
        setHandoff({ reason: parsed.reason, confidence: parsed.confidence })
      } else if (parsed.type === 'error') {
        setMessages((prev) => [
          ...prev,
          { id: `error-${Date.now()}`, role: 'bot', content: `Error: ${parsed.message}`, citations: [], actions: [] },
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
  }, [conversationId])

  const sendMessage = React.useCallback(
    (content: string) => {
      if (!content.trim() || !socketRef.current) return
      setMessages((prev) => [...prev, { id: `customer-${Date.now()}`, role: 'customer', content, citations: [], actions: [] }])
      const payload: WSMessage = { type: 'client_message', conversation_id: conversationId, content }
      socketRef.current.send(JSON.stringify(payload))
    },
    [conversationId],
  )

  return { status, messages, handoff, sendMessage }
}
