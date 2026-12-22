import type { ServerWSMessage, TurnResult, WSMessage } from './types'

/** Scripted stand-in for the real `/v1/chat/ws` connection, used by
 * `widget/demo.html` (`data-mock="true"`) so the demo works with no
 * backend at all. Mirrors the shape `WidgetSocket` expects from a real
 * `WebSocket` (send + message/open/close events). */
export class MockSocket extends EventTarget {
  private conversationId = `demo-${Date.now()}`

  constructor() {
    super()
    window.setTimeout(() => this.dispatchEvent(new Event('open')), 200)
  }

  send(data: string): void {
    const parsed = JSON.parse(data) as WSMessage
    if (parsed.type !== 'user.message') return

    const reply =
      'Thanks for reaching out! This is a demo reply from the SupportDesk widget running fully offline, with a citation attached [1].'
    const result: TurnResult = {
      conversation_id: this.conversationId,
      message_id: `demo-msg-${Date.now()}`,
      text: reply,
      citations: [{ chunk_id: 'c1', document_id: 'd1', label: 'FAQ, p.1' }],
      actions: [],
      handed_off: false,
      handoff_reason: null,
      confidence: 0.9,
      grounding_score: 1,
      steps: [],
      trace_url: null,
    }
    window.setTimeout(() => {
      const message: ServerWSMessage = { type: 'message.final', result }
      this.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(message) }))
    }, 600)
  }

  close(): void {
    this.dispatchEvent(new Event('close'))
  }
}
