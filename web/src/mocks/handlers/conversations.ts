import { HttpResponse, http } from 'msw'

import type { ConversationDetail, ConversationListResponse, ConversationStatus, ConversationSummary } from '@/api/pending'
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
]
