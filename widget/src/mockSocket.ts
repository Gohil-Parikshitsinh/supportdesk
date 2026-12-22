import type { WSAgentMessage, WSMessage } from './types'

/** Scripted stand-in for the real `/v1/chat/ws` connection, used by
 * `widget/demo.html` (`data-mock="true"`) so the demo works with no
 * backend at all. Mirrors the shape `WidgetSocket` expects from a real
 * `WebSocket` (send + message/open/close events). */
export class MockSocket extends EventTarget {
  constructor() {
    super()
    window.setTimeout(() => this.dispatchEvent(new Event('open')), 200)
  }

  send(data: string): void {
    const parsed = JSON.parse(data) as WSMessage
    if (parsed.type !== 'client_message') return

    const reply =
      'Thanks for reaching out! This is a demo reply from the SupportDesk widget running fully offline, with a citation attached [1].'
    const message: WSAgentMessage = {
      type: 'agent_message',
      conversation_id: parsed.conversation_id,
      message_id: `demo-${Date.now()}`,
      content: reply,
      citations: [{ chunk_id: 'c1', document_id: 'd1', section: 'FAQ', page: 1, citation_label: '[1]' }],
      actions: [],
    }
    window.setTimeout(() => {
      this.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(message) }))
    }, 600)
  }

  close(): void {
    this.dispatchEvent(new Event('close'))
  }
}
