import { getStrings, type Lang } from './i18n'
import { MockSocket } from './mockSocket'
import { STYLES } from './styles'
import type { ChatMessage, WSMessage } from './types'

interface SocketLike {
  send(data: string): void
  close(): void
  addEventListener(type: 'open' | 'message' | 'close', listener: (event: Event) => void): void
}

const BUBBLE_ICON = `<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 3C6.48 3 2 6.94 2 11.8c0 2.63 1.33 4.98 3.44 6.6-.15 1.2-.58 2.5-1.27 3.5-.1.15.02.35.2.32 1.7-.28 3.1-.98 4.1-1.68.8.2 1.65.3 2.53.3 5.52 0 10-3.94 10-8.8S17.52 3 12 3Z" fill="currentColor"/></svg>`
const CLOSE_ICON_HTML = '&times;'

function findScriptConfig() {
  const script =
    (document.currentScript as HTMLScriptElement | null) ??
    (document.querySelector('script[data-key]') as HTMLScriptElement | null)

  const key = script?.getAttribute('data-key') ?? ''
  const apiBase = script?.getAttribute('data-api-base') ?? ''
  const lang = (script?.getAttribute('data-lang') as Lang | null) ?? 'en'
  const mock = script?.getAttribute('data-mock') === 'true'

  return { key, apiBase, lang, mock }
}

function createSocket(apiBase: string, conversationId: string | null, widgetKey: string, mock: boolean): SocketLike {
  if (mock) return new MockSocket()
  const base = apiBase || window.location.origin
  const wsUrl = new URL('/v1/chat/ws', base.replace(/^http/, 'ws'))
  if (conversationId) wsUrl.searchParams.set('conversation_id', conversationId)
  wsUrl.searchParams.set('key', widgetKey)
  return new WebSocket(wsUrl) as unknown as SocketLike
}

let clientMsgCounter = 0
function nextClientMsgId(): string {
  clientMsgCounter += 1
  return `widget-${Date.now()}-${clientMsgCounter.toString(36)}`
}

class SupportDeskWidget {
  private root: HTMLElement
  private shadow: ShadowRoot
  private lang: Lang
  private socket: SocketLike | null = null
  private messages: ChatMessage[] = []
  private streamingId: string | null = null
  private panelOpen = false
  private conversationId: string | null = null
  /** Shown as soon as the customer sends a message, cleared on the first
   * token/final reply -- "feedback within 100ms" even though the FakeLLM
   * (or mock socket) can take a moment to actually start streaming. */
  private awaitingReply = false

  private panelEl!: HTMLDivElement
  private bubbleEl!: HTMLButtonElement
  private messagesEl!: HTMLDivElement
  private inputEl!: HTMLTextAreaElement
  private sendBtnEl!: HTMLButtonElement
  private statusEl!: HTMLSpanElement
  private handoffEl!: HTMLDivElement
  private langBtnEl!: HTMLButtonElement

  constructor(
    private config: { key: string; apiBase: string; mock: boolean },
    lang: Lang,
  ) {
    this.lang = lang
    this.root = document.createElement('div')
    this.root.id = 'supportdesk-widget-root'
    document.body.appendChild(this.root)
    this.shadow = this.root.attachShadow({ mode: 'open' })
    this.render()
    this.connect()
  }

  private t() {
    return getStrings(this.lang)
  }

  private render() {
    const style = document.createElement('style')
    style.textContent = STYLES
    this.shadow.appendChild(style)

    const strings = this.t()

    this.bubbleEl = document.createElement('button')
    this.bubbleEl.className = 'sd-bubble'
    this.bubbleEl.type = 'button'
    this.bubbleEl.setAttribute('aria-label', strings.bubbleLabel)
    this.bubbleEl.innerHTML = BUBBLE_ICON
    this.bubbleEl.addEventListener('click', () => this.togglePanel())
    this.shadow.appendChild(this.bubbleEl)

    this.panelEl = document.createElement('div')
    this.panelEl.className = 'sd-panel'
    this.panelEl.hidden = true
    this.panelEl.setAttribute('role', 'dialog')
    this.panelEl.setAttribute('aria-modal', 'true')
    this.panelEl.setAttribute('aria-label', strings.panelTitle)

    const header = document.createElement('div')
    header.className = 'sd-header'
    const titleWrap = document.createElement('div')
    const title = document.createElement('p')
    title.className = 'sd-header-title'
    title.textContent = strings.panelTitle
    this.statusEl = document.createElement('span')
    this.statusEl.className = 'sd-header-status'
    this.statusEl.textContent = strings.connecting
    titleWrap.append(title, this.statusEl)

    const actions = document.createElement('div')
    actions.className = 'sd-header-actions'
    this.langBtnEl = document.createElement('button')
    this.langBtnEl.type = 'button'
    this.langBtnEl.className = 'sd-lang-btn'
    this.langBtnEl.textContent = this.lang === 'en' ? 'हिं' : 'EN'
    this.langBtnEl.setAttribute('aria-label', 'Switch language')
    this.langBtnEl.addEventListener('click', () => this.switchLang())

    const closeBtn = document.createElement('button')
    closeBtn.type = 'button'
    closeBtn.className = 'sd-close-btn'
    closeBtn.innerHTML = CLOSE_ICON_HTML
    closeBtn.setAttribute('aria-label', strings.close)
    closeBtn.addEventListener('click', () => this.togglePanel(false))

    actions.append(this.langBtnEl, closeBtn)
    header.append(titleWrap, actions)

    this.handoffEl = document.createElement('div')
    this.handoffEl.className = 'sd-handoff-banner'
    this.handoffEl.hidden = true

    this.messagesEl = document.createElement('div')
    this.messagesEl.className = 'sd-messages'
    this.messagesEl.setAttribute('role', 'log')
    this.messagesEl.setAttribute('aria-live', 'polite')

    const footer = document.createElement('form')
    footer.className = 'sd-footer'
    this.inputEl = document.createElement('textarea')
    this.inputEl.className = 'sd-input'
    this.inputEl.rows = 1
    this.inputEl.placeholder = strings.inputPlaceholder
    this.inputEl.setAttribute('aria-label', strings.inputPlaceholder)
    this.inputEl.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault()
        this.handleSend()
      }
    })

    this.sendBtnEl = document.createElement('button')
    this.sendBtnEl.type = 'submit'
    this.sendBtnEl.className = 'sd-send-btn'
    this.sendBtnEl.textContent = strings.send

    footer.addEventListener('submit', (e) => {
      e.preventDefault()
      this.handleSend()
    })
    footer.append(this.inputEl, this.sendBtnEl)

    const powered = document.createElement('div')
    powered.className = 'sd-powered'
    powered.textContent = strings.poweredBy

    this.panelEl.append(header, this.handoffEl, this.messagesEl, footer, powered)
    this.shadow.appendChild(this.panelEl)

    this.shadow.addEventListener('keydown', (e) => {
      if ((e as KeyboardEvent).key === 'Escape' && this.panelOpen) this.togglePanel(false)
    })

    this.renderMessages()
  }

  private switchLang() {
    this.lang = this.lang === 'en' ? 'hi' : 'en'
    const wasOpen = this.panelOpen
    // Re-render static strings in place without losing socket/message state.
    this.shadow.innerHTML = ''
    this.render()
    if (wasOpen) {
      this.panelOpen = false // togglePanel(true) below treats this as a fresh open
      this.togglePanel(true)
    }
  }

  private connect() {
    this.socket = createSocket(this.config.apiBase, this.conversationId, this.config.key, this.config.mock)
    this.socket.addEventListener('open', () => {
      this.statusEl.textContent = this.t().connected
    })
    this.socket.addEventListener('close', () => {
      this.statusEl.textContent = this.t().disconnected
    })
    this.socket.addEventListener('message', (event) => {
      const parsed = JSON.parse((event as MessageEvent<string>).data) as WSMessage
      this.handleServerMessage(parsed)
    })
  }

  private handleServerMessage(message: WSMessage) {
    this.awaitingReply = false
    if (message.type === 'message.delta') {
      if (this.streamingId) {
        const existing = this.messages.find((m) => m.id === this.streamingId)
        if (existing) existing.content += message.text
      } else {
        const id = `streaming-${Date.now()}`
        this.streamingId = id
        this.messages.push({ id, role: 'assistant', content: message.text, citations: [] })
      }
    } else if (message.type === 'message.final') {
      this.conversationId = message.result.conversation_id
      this.messages = this.messages.filter((m) => m.id !== this.streamingId)
      this.streamingId = null
      this.messages.push({
        id: message.result.message_id,
        role: 'assistant',
        content: message.result.text,
        citations: message.result.citations,
      })
    } else if (message.type === 'handoff.started') {
      this.handoffEl.hidden = false
      this.handoffEl.textContent = this.t().handingOff
    }
    this.renderMessages()
  }

  private handleSend() {
    const text = this.inputEl.value.trim()
    if (!text || !this.socket) return
    this.messages.push({ id: `user-${Date.now()}`, role: 'user', content: text, citations: [] })
    this.awaitingReply = true
    this.renderMessages()
    const payload = { type: 'user.message' as const, text, client_msg_id: nextClientMsgId() }
    this.socket.send(JSON.stringify(payload))
    this.inputEl.value = ''
  }

  private renderMessages() {
    this.messagesEl.innerHTML = ''
    if (this.messages.length === 0 && !this.awaitingReply) {
      const empty = document.createElement('p')
      empty.className = 'sd-empty'
      empty.textContent = this.t().empty
      this.messagesEl.appendChild(empty)
      return
    }
    for (const message of this.messages) {
      const el = document.createElement('div')
      el.className = `sd-msg sd-msg-${message.role}`
      el.textContent = message.content
      for (const citation of message.citations) {
        const chip = document.createElement('span')
        chip.className = 'sd-citation'
        chip.textContent = citation.label
        el.appendChild(document.createElement('br'))
        el.appendChild(chip)
      }
      this.messagesEl.appendChild(el)
    }
    // Only show the typing dots before the bot's first token arrives --
    // once streaming starts, the growing message bubble itself is the
    // feedback, so the indicator would just look like a stray reply.
    if (this.awaitingReply && !this.streamingId) {
      const typing = document.createElement('div')
      typing.className = 'sd-typing'
      typing.setAttribute('role', 'status')
      typing.setAttribute('aria-label', this.t().connecting)
      typing.append(document.createElement('span'), document.createElement('span'), document.createElement('span'))
      this.messagesEl.appendChild(typing)
    }
    this.messagesEl.scrollTop = this.messagesEl.scrollHeight
  }

  private togglePanel(force?: boolean) {
    this.panelOpen = force ?? !this.panelOpen
    if (this.panelOpen) {
      // Wave 3 (W3B-005): hide the launcher bubble while the panel is
      // open (flagged as a non-blocking nit in the wave-2 UI review --
      // both were visible at once, redundant and crowding the corner of
      // the host page) -- `hidden` immediately, no transition, since the
      // panel itself is what visibly opens in this corner.
      this.bubbleEl.hidden = true
      this.panelEl.hidden = false
      // Force layout so the opacity/transform transition runs from the
      // "closed" state instead of jumping straight to "open".
      void this.panelEl.offsetHeight
      this.panelEl.classList.add('sd-panel-open')
      this.inputEl.focus()
    } else {
      this.panelEl.classList.remove('sd-panel-open')
      let done = false
      const hide = () => {
        if (done) return
        done = true
        this.panelEl.hidden = true
        this.bubbleEl.hidden = false
        // Moving focus back to the bubble only makes sense once it's
        // actually visible again -- doing this earlier (while
        // `hidden`) would silently drop focus instead of moving it.
        this.bubbleEl.focus()
        this.panelEl.removeEventListener('transitionend', onDone)
      }
      const onDone = (e: TransitionEvent) => {
        if (e.propertyName === 'opacity') hide()
      }
      this.panelEl.addEventListener('transitionend', onDone)
      // Fallback for `prefers-reduced-motion` (no transition fires at
      // all) or any browser quirk -- never leaves the panel stuck open
      // (and never leaves the bubble stuck hidden alongside it).
      setTimeout(hide, 200)
    }
  }
}

function init() {
  const { key, apiBase, lang, mock } = findScriptConfig()
  if (!key) {
    console.error('SupportDesk widget: missing required data-key attribute on the script tag.')
    return
  }
  new SupportDeskWidget({ key, apiBase, mock }, lang)
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init)
} else {
  init()
}
