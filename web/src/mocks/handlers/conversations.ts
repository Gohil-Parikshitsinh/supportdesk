import { HttpResponse, http } from 'msw'

import type { ConversationStatus, HandoffReplyRequest, HandoffResolveRequest } from '@/api/pending'
import { getTenantState, mockId, resolveTenantFromKey } from '@/mocks/fixtures'

function unauthorized() {
  return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing key', details: {} } }, { status: 401 })
}

export const conversationHandlers = [
  http.get('*/v1/conversations', ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const url = new URL(request.url)
    const status = url.searchParams.get('status') as ConversationStatus | null
    const state = getTenantState(resolved.tenant.slug)
    const list = state.conversations
      .filter((c) => !status || c.status === status)
      .map(({ messages: _messages, ...summary }) => summary)
    return HttpResponse.json(list)
  }),

  http.get('*/v1/conversations/:id', ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const state = getTenantState(resolved.tenant.slug)
    const conversation = state.conversations.find((c) => c.id === params.id)
    if (!conversation) {
      return HttpResponse.json({ error: { code: 'not_found', message: 'Conversation not found', details: {} } }, { status: 404 })
    }
    return HttpResponse.json(conversation)
  }),

  // PENDING (docs/DECISIONS.md P3-010): handoff actions operate on the
  // handoff id embedded in a conversation, found by scanning for it --
  // there's no separate handoffs collection in this mock.
  http.post('*/v1/handoffs/:id/claim', ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const state = getTenantState(resolved.tenant.slug)
    const conversation = state.conversations.find((c) => c.handoff?.id === params.id)
    if (!conversation?.handoff) {
      return HttpResponse.json({ error: { code: 'not_found', message: 'Handoff not found', details: {} } }, { status: 404 })
    }
    conversation.handoff.claimed_by = 'You'
    return HttpResponse.json(conversation)
  }),

  http.post('*/v1/handoffs/:id/reply', async ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as HandoffReplyRequest
    const state = getTenantState(resolved.tenant.slug)
    const conversation = state.conversations.find((c) => c.handoff?.id === params.id)
    if (!conversation) {
      return HttpResponse.json({ error: { code: 'not_found', message: 'Handoff not found', details: {} } }, { status: 404 })
    }
    const message = {
      id: mockId('msg'),
      role: 'agent' as const,
      content: body.content,
      citations: [],
      actions: [],
      created_at: new Date().toISOString(),
    }
    conversation.messages.push(message)
    conversation.last_message_preview = body.content
    conversation.last_message_at = message.created_at
    return HttpResponse.json(message, { status: 201 })
  }),

  http.post('*/v1/handoffs/:id/resolve', async ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as HandoffResolveRequest
    const state = getTenantState(resolved.tenant.slug)
    const conversation = state.conversations.find((c) => c.handoff?.id === params.id)
    if (!conversation) {
      return HttpResponse.json({ error: { code: 'not_found', message: 'Handoff not found', details: {} } }, { status: 404 })
    }
    conversation.status = body.hand_back_to_bot ? 'open' : 'resolved'
    conversation.handoff = null
    return HttpResponse.json(conversation)
  }),
]
