import type { AgentEvent, ServerWSMessage, TurnResult, WSMessage } from '@/api/pending'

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

let idCounter = 0
function nextId(prefix: string) {
  idCounter += 1
  return `${prefix}_${idCounter}`
}

function step(name: AgentEvent['step'], detail: Record<string, unknown> = {}): AgentEvent {
  return { step: name, status: 'done', detail, ts: new Date().toISOString() }
}

function buildReply(
  conversationId: string,
  userText: string,
): { tokens: string[]; result: TurnResult; handoffReason: string | null } {
  const lower = userText.toLowerCase()
  const shouldEscalate = ESCALATION_KEYWORDS.some((kw) => lower.includes(kw))

  if (shouldEscalate) {
    const sentence = "I understand this needs a closer look -- I'm connecting you with a member of our team now."
    return {
      tokens: sentence.split(' '),
      result: {
        conversation_id: conversationId,
        message_id: nextId('msg'),
        text: sentence,
        citations: [],
        actions: [
          {
            tool_name: 'check_order_status',
            args: {},
            verdict: 'escalate',
            reason: 'Escalation keyword detected in the customer message.',
            result_summary: null,
            executed: false,
          },
        ],
        handed_off: true,
        handoff_reason: 'Escalation keyword detected in the customer message.',
        confidence: 0.22,
        grounding_score: null,
        steps: [
          step('guard', { verdict: 'allow' }),
          step('route', { intent: 'question' }),
          step('retrieve', { n_results: 0 }),
          step('validate', { verdict: 'escalate', rule: 'escalation.topics' }),
          step('handoff', { reason: 'Escalation keyword detected in the customer message.' }),
        ],
        trace_url: null,
      },
      handoffReason: 'Escalation keyword detected in the customer message.',
    }
  }

  const sentence =
    "Thanks for your message! Based on our policy documentation [1], here's what I can tell you: this is a demo reply in the Chat playground, streamed word-by-word over the (mocked) WebSocket contract, with a citation and an allowed tool call attached."
  return {
    tokens: sentence.split(' '),
    result: {
      conversation_id: conversationId,
      message_id: nextId('msg'),
      text: sentence,
      citations: [{ chunk_id: nextId('chunk'), document_id: nextId('doc'), label: 'Overview §1, p.1' }],
      actions: [
        {
          tool_name: 'check_order_status',
          args: { order_id: 'DEMO-0001' },
          verdict: 'allow',
          reason: 'Read-only lookup, always allowed.',
          result_summary: 'HTTP 200: delivered',
          executed: true,
        },
      ],
      handed_off: false,
      handoff_reason: null,
      confidence: 0.92,
      grounding_score: 1,
      steps: [
        step('guard', { verdict: 'allow' }),
        step('route', { intent: 'question' }),
        step('retrieve', { n_results: 1 }),
        step('validate', { verdict: 'allow', rule: 'actions.check_order_status.allowed' }),
        step('tool', { tool: 'check_order_status' }),
        step('respond', { handoff: false, grounding_score: 1 }),
      ],
      trace_url: null,
    },
    handoffReason: null,
  }
}

export class MockChatSocket extends EventTarget implements ChatSocketLike {
  private conversationId = nextId('conv')

  constructor() {
    super()
    window.setTimeout(() => this.dispatchEvent(new Event('open')), 150)
  }

  send(data: string): void {
    const parsed = JSON.parse(data) as WSMessage
    if (parsed.type !== 'user.message') return

    const { tokens, result, handoffReason } = buildReply(this.conversationId, parsed.text)

    // FIX-003: every event fires back-to-back (no artificial per-step/
    // per-token stagger) -- a real backend turn (FakeLLM) sends its whole
    // agent.step/message.delta/message.final sequence in rapid
    // succession too, and the staggered timing this mock used to have
    // masked a real race in useChatSocket's message.final handler
    // (consumers never saw it fail locally against this mock, only
    // against the real backend). See docs/DECISIONS.md FIX-003.
    result.steps.forEach((event) => {
      window.setTimeout(() => this.emit({ type: 'agent.step', event }), 0)
    })

    tokens.forEach((word, i) => {
      window.setTimeout(
        () => this.emit({ type: 'message.delta', text: i === 0 ? word : ` ${word}` }),
        0,
      )
    })

    window.setTimeout(() => {
      if (handoffReason) this.emit({ type: 'handoff.started', reason: handoffReason })
      this.emit({ type: 'message.final', result })
    }, 0)
  }

  private emit(message: ServerWSMessage) {
    this.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(message) }))
  }

  close(): void {
    this.dispatchEvent(new Event('close'))
  }
}
