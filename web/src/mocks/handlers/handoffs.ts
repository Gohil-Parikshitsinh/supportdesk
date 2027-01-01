import { HttpResponse, http, ws } from 'msw'

import type { HandoffClaimRequest, HandoffListResponse, HandoffReplyRequest, HandoffResolveRequest, HandoffStatus } from '@/api/pending'
import {
  HandoffConflictError,
  HandoffNotFoundError,
  claimHandoff,
  listHandoffs,
  replyToHandoff,
  resolveHandoff,
  resolveTenantFromKey,
  simulateIncomingHandoff,
  subscribeHandoffEvents,
  type TenantSlug,
} from '@/mocks/fixtures'

function unauthorized() {
  return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing or invalid key', details: {} } }, { status: 401 })
}

function notFound(message: string) {
  return HttpResponse.json({ error: { code: 'not_found', message, details: {} } }, { status: 404 })
}

function conflict(message: string) {
  return HttpResponse.json({ error: { code: 'conflict', message, details: {} } }, { status: 409 })
}

export const handoffHandlers = [
  http.get('*/v1/handoffs', ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const url = new URL(request.url)
    const status = url.searchParams.get('status') as HandoffStatus | null
    // Real cursor-based paging (`docs/CONTRACTS.md`: `cursor`/`limit`
    // query params, `next_cursor` in the response) -- item 20, Wave 4
    // Codex finding PR #3. `cursor` is the previous page's last item's
    // `id`; this tenant's seeded handoff counts are small enough that a
    // real UI never hits a second page at the frontend's real
    // (100-item) page size, so `useHandoffs.test.tsx` exercises this
    // with its own small-`limit` `server.use` override.
    const limitParam = Number(url.searchParams.get('limit'))
    const limit = Number.isFinite(limitParam) && limitParam > 0 ? limitParam : 100
    const cursor = url.searchParams.get('cursor')
    const all = listHandoffs(resolved.tenant.slug, status ?? undefined)
    const startIndex = cursor ? Math.max(0, all.findIndex((h) => h.id === cursor) + 1) : 0
    const items = all.slice(startIndex, startIndex + limit)
    const next_cursor = startIndex + items.length < all.length ? (items.at(-1)?.id ?? null) : null
    const body: HandoffListResponse = { items, next_cursor }
    return HttpResponse.json(body)
  }),

  http.post('*/v1/handoffs/:id/claim', async ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as HandoffClaimRequest
    try {
      const item = claimHandoff(resolved.tenant.slug, String(params.id), body.agent_name)
      return HttpResponse.json(item)
    } catch (err) {
      if (err instanceof HandoffNotFoundError) return notFound(err.message)
      if (err instanceof HandoffConflictError) return conflict(err.message)
      throw err
    }
  }),

  http.post('*/v1/handoffs/:id/reply', async ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as HandoffReplyRequest
    try {
      const { message, conversationId } = replyToHandoff(resolved.tenant.slug, String(params.id), body.content)
      return HttpResponse.json(
        { id: message.id, conversation_id: conversationId, role: message.role, content: message.content, created_at: message.created_at },
        { status: 201 },
      )
    } catch (err) {
      if (err instanceof HandoffNotFoundError) return notFound(err.message)
      if (err instanceof HandoffConflictError) return conflict(err.message)
      throw err
    }
  }),

  http.post('*/v1/handoffs/:id/resolve', async ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as HandoffResolveRequest
    try {
      const item = resolveHandoff(resolved.tenant.slug, String(params.id), body.hand_back_to_bot)
      return HttpResponse.json(item)
    } catch (err) {
      if (err instanceof HandoffNotFoundError) return notFound(err.message)
      if (err instanceof HandoffConflictError) return conflict(err.message)
      throw err
    }
  }),
]

// ---------------------------------------------------------------------------
// WS /v1/handoffs/ws -- mirrors `app/routers/handoffs.py::handoffs_ws`:
// auth via a `key` query param, server -> client only, relaying every
// `handoff.created` / `handoff.updated` / `conversation.message` event
// published for the tenant. See docs/DESIGN.md UI-102.
// ---------------------------------------------------------------------------

const handoffsWsLink = ws.link('ws://localhost:8000/v1/handoffs/ws')

export const handoffWsHandlers = [
  handoffsWsLink.addEventListener('connection', ({ client }) => {
    const key = new URL(client.url).searchParams.get('key')
    const resolved = resolveTenantFromKey(key ? `Bearer ${key}` : null)
    if (!resolved) {
      client.close(4401, 'unauthorized')
      return
    }
    const slug: TenantSlug = resolved.tenant.slug

    const unsubscribe = subscribeHandoffEvents(slug, (event) => {
      client.send(JSON.stringify(event))
    })

    // Demo-only heartbeat: occasionally simulate a brand-new escalation
    // arriving on its own, so the live queue has something to react to
    // in a frontend-only sandbox with no real agent behind it.
    const interval = setInterval(() => {
      simulateIncomingHandoff(slug)
    }, 45_000)

    client.addEventListener('close', () => {
      unsubscribe()
      clearInterval(interval)
    })
  }),
]
