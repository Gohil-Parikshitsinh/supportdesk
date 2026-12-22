import type { WSAgentMessage, WSAgentToken, WSHandoff, WSMessage } from '@/api/pending'

/** Same tiny interface a `WebSocket` wrapper exposes (send + message/open/
 * close events) so `useChatSocket` can swap this for a real connection
 * later by changing one constructor call. See docs/DECISIONS.md P3-007. */
export interface ChatSocketLike {
  send(data: string): void
  close(): void
  addEventListener(type: 'open' | 'message' | 'close', listener: (event: MessageEvent<string> | Event) => void): void
  removeEventListener(type: 'open' | 'message' | 'close', listener: (event: MessageEvent<string> | Event) => void): void
}

const ESCALATION_KEYWORDS = ['fraud', 'illegal', 'manager', 'lawsuit', 'lawyer', 'complaint']

let tokenCounter = 0
function nextId(prefix: string) {
  tokenCounter += 1
  return `${prefix}_${tokenCounter}`
}

function buildReply(conversationId: string, userText: string): { tokens: string[]; message: WSAgentMessage; handoff: WSHandoff | null } {
  const lower = userText.toLowerCase()
  const shouldEscalate = ESCALATION_KEYWORDS.some((kw) => lower.includes(kw))

  if (shouldEscalate) {
    const sentence = "I understand this needs a closer look -- I'm connecting you with a member of our team now."
    return {
      tokens: sentence.split(' '),
      message: {
        type: 'agent_message',
        conversation_id: conversationId,
        message_id: nextId('msg'),
        content: sentence,
        citations: [],
        actions: [
          {
            id: nextId('act'),
            tool_name: 'check_order_status',
            verdict: 'escalate',
            reason: 'Escalation keyword detected in the customer message.',
            arguments: {},
            result: null,
          },
        ],
      },
      handoff: {
        type: 'handoff',
        conversation_id: conversationId,
        reason: 'Escalation keyword detected in the customer message.',
        confidence: 0.22,
      },
    }
  }

  const sentence = `Thanks for your message! Based on our policy documentation [1], here's what I can tell you: this is a demo reply in the Chat playground, streamed token-by-token over the (mocked) WebSocket contract, with a citation and an allowed tool call attached.`
  return {
    tokens: sentence.split(' '),
    message: {
      type: 'agent_message',
      conversation_id: conversationId,
      message_id: nextId('msg'),
      content: sentence,
      citations: [
        {
          chunk_id: nextId('chunk'),
          document_id: nextId('doc'),
          section: 'Overview',
          page: 1,
          citation_label: '[1]',
        },
      ],
      actions: [
        {
          id: nextId('act'),
          tool_name: 'check_order_status',
          verdict: 'allow',
          reason: 'Read-only lookup, always allowed.',
          arguments: { order_id: 'DEMO-0001' },
          result: { status: 'delivered' },
        },
      ],
    },
    handoff: null,
  }
}

export class MockChatSocket extends EventTarget implements ChatSocketLike {
  constructor() {
    super()
    window.setTimeout(() => this.dispatchEvent(new Event('open')), 150)
  }

  send(data: string): void {
    const parsed = JSON.parse(data) as WSMessage
    if (parsed.type !== 'client_message') return

    const { tokens, message, handoff } = buildReply(parsed.conversation_id, parsed.content)

    tokens.forEach((word, i) => {
      window.setTimeout(
        () => {
          const token: WSAgentToken = {
            type: 'agent_token',
            conversation_id: parsed.conversation_id,
            token: i === 0 ? word : ` ${word}`,
          }
          this.emit(token)
        },
        200 + i * 40,
      )
    })

    window.setTimeout(
      () => {
        this.emit(message)
        if (handoff) this.emit(handoff)
      },
      200 + tokens.length * 40 + 100,
    )
  }

  private emit(message: WSMessage) {
    this.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(message) }))
  }

  close(): void {
    this.dispatchEvent(new Event('close'))
  }
}
