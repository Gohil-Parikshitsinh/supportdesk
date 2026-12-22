import { HttpResponse, http } from 'msw'

import type { UsageDailyPoint } from '@/api/pending'
import { getTenantState, resolveTenantFromKey } from '@/mocks/fixtures'

function seededRandom(seed: number): () => number {
  let state = seed
  return () => {
    state = (state * 1_103_515_245 + 12_345) & 0x7fffffff
    return state / 0x7fffffff
  }
}

export const usageHandlers = [
  http.get('*/v1/usage', ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing key', details: {} } }, { status: 401 })

    const url = new URL(request.url)
    const to = url.searchParams.get('to') ?? new Date().toISOString().slice(0, 10)
    const from = url.searchParams.get('from') ?? new Date(Date.now() - 13 * 86_400_000).toISOString().slice(0, 10)

    const rand = seededRandom(resolved.tenant.id.charCodeAt(0) + resolved.tenant.id.charCodeAt(1))
    const daily: UsageDailyPoint[] = Array.from({ length: 14 }, (_, i) => {
      const date = new Date(Date.now() - (13 - i) * 86_400_000).toISOString().slice(0, 10)
      const conversations = Math.round(20 + rand() * 40)
      const escalations = Math.round(conversations * (0.08 + rand() * 0.1))
      const resolved_by_bot = conversations - escalations
      const tool_calls = Math.round(conversations * (1.2 + rand() * 1.5))
      return { date, conversations, resolved_by_bot, escalations, tool_calls }
    })

    const totalConversations = daily.reduce((sum, d) => sum + d.conversations, 0)
    const totalEscalations = daily.reduce((sum, d) => sum + d.escalations, 0)
    const totalResolved = daily.reduce((sum, d) => sum + d.resolved_by_bot, 0)
    const totalToolCalls = daily.reduce((sum, d) => sum + d.tool_calls, 0)

    const state = getTenantState(resolved.tenant.slug)
    const recent_escalations = state.conversations
      .filter((c) => c.status === 'escalated')
      .map(({ messages: _messages, ...summary }) => summary)

    return HttpResponse.json({
      from,
      to,
      totals: {
        conversations: totalConversations,
        resolution_rate: Number((totalResolved / Math.max(1, totalConversations)).toFixed(3)),
        escalations: totalEscalations,
        tool_calls: totalToolCalls,
      },
      daily,
      recent_escalations,
    })
  }),
]
