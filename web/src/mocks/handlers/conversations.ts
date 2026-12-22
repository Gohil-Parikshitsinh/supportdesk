import { HttpResponse, http } from 'msw'

import type {
  ConversationDetail,
  ConversationListResponse,
  ConversationStatus,
  ConversationSummary,
  HandoffReplyRequest,
  HandoffResolveRequest,
} from '@/api/pending'
import type { FixtureConversation } from '@/mocks/fixtures'
import { getTenantState, mockId, resolveTenantFromKey } from '@/mocks/fixtures'

function unauthorized() {
  return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing key', details: {} } }, { status: 401 })
}

function notFound(message: string) {
  return HttpResponse.json({ error: { code: 'not_found', message, details: {} } }, { status: 404 })
}

function toSummary(c: FixtureConversation): ConversationSummary {
  return {
    id: c.id,
    customer_ref: c.customer_ref,
    customer_label: c.customer_label,
    status: c.status,
    channel: c.channel,
    last_message_preview: c.last_message_preview,
    last_message_at: c.last_message_at,
    created_at: c.created_at,
    updated_at: c.updated_at,
    handoff: c.handoff,
  }
}

function toDetail(c: FixtureConversation): ConversationDetail {
  return {
    conversation: toSummary(c),
    messages: c.messages,
    actions: c.messages.flatMap((m) =>
      m.actions.map((a) => ({ ...a, id: mockId('act'), created_at: m.created_at })),
    ),
  }
}

export const conversationHandlers = [
  http.get('*/v1/conversations', ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const url = new URL(request.url)
    const status = url.searchParams.get('status') as ConversationStatus | null
    const state = getTenantState(resolved.tenant.slug)
    const list = state.conversations.filter((c) => !status || c.status === status)
    const body: ConversationListResponse = {
      conversations: list.map(toSummary),
      next_cursor: null,
    }
    return HttpResponse.json(body)
  }),

  http.get('*/v1/conversations/:id', ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const state = getTenantState(resolved.tenant.slug)
    const conversation = state.conversations.find((c) => c.id === params.id)
    if (!conversation) return notFound('Conversation not found')
    return HttpResponse.json(toDetail(conversation))
  }),

  // PENDING (docs/DECISIONS.md P3-010, still true in Phase 4 -- see
  // docs/CONTRACTS.md "Frontend wiring"): handoff actions operate on the
  // handoff id embedded in a conversation, found by scanning for it --
  // there's no real /v1/handoffs endpoint yet (Phase 5).
  http.post('*/v1/handoffs/:id/claim', ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const state = getTenantState(resolved.tenant.slug)
    const conversation = state.conversations.find((c) => c.handoff?.id === params.id)
    if (!conversation?.handoff) return notFound('Handoff not found')
    conversation.handoff.claimed_by = 'You'
    return HttpResponse.json(toDetail(conversation))
  }),

  http.post('*/v1/handoffs/:id/reply', async ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as HandoffReplyRequest
    const state = getTenantState(resolved.tenant.slug)
    const conversation = state.conversations.find((c) => c.handoff?.id === params.id)
    if (!conversation) return notFound('Handoff not found')
    const message = {
      id: mockId('msg'),
      role: 'human_agent' as const,
      content: body.content,
      citations: [],
      actions: [],
      steps: [],
      created_at: new Date().toISOString(),
    }
    conversation.messages.push(message)
    conversation.last_message_preview = body.content
    conversation.last_message_at = message.created_at
    conversation.updated_at = message.created_at
    return HttpResponse.json(message, { status: 201 })
  }),

  http.post('*/v1/handoffs/:id/resolve', async ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as HandoffResolveRequest
    const state = getTenantState(resolved.tenant.slug)
    const conversation = state.conversations.find((c) => c.handoff?.id === params.id)
    if (!conversation) return notFound('Handoff not found')
    conversation.status = body.hand_back_to_bot ? 'bot' : 'closed'
    conversation.handoff = null
    return HttpResponse.json(toDetail(conversation))
  }),
]
