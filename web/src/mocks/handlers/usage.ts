import { HttpResponse, http } from 'msw'

import type { UsageDailyPoint } from '@/api/pending'
import { resolveTenantFromKey } from '@/mocks/fixtures'

function seededRandom(seed: number): () => number {
  let state = seed
  return () => {
    state = (state * 1_103_515_245 + 12_345) & 0x7fffffff
    return state / 0x7fffffff
  }
}

/** Days between two `YYYY-MM-DD` dates, inclusive of both ends. */
function daySpan(from: string, to: string): number {
  const days = Math.round((new Date(to).getTime() - new Date(from).getTime()) / 86_400_000) + 1
  return Math.max(1, days)
}

export const usageHandlers = [
  http.get('*/v1/usage', ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing key', details: {} } }, { status: 401 })

    const url = new URL(request.url)
    const to = url.searchParams.get('to') ?? new Date().toISOString().slice(0, 10)
    const from = url.searchParams.get('from') ?? new Date(Date.now() - 13 * 86_400_000).toISOString().slice(0, 10)
    const span = daySpan(from, to)

    // Seed deterministically from tenant + the requested range (not just
    // the tenant) so different date ranges -- including the "previous
    // period" the dashboard fetches for its change-vs-last-period deltas
    // -- return different, but stable-per-range, numbers instead of the
    // same 14 days reshuffled underneath a different x-axis.
    const seed = `${resolved.tenant.id}:${from}:${to}`.split('').reduce((s, ch) => s + ch.charCodeAt(0), 0)
    const rand = seededRandom(seed)
    const fromDate = new Date(from)
    const daily: UsageDailyPoint[] = Array.from({ length: span }, (_, i) => {
      const date = new Date(fromDate.getTime() + i * 86_400_000).toISOString().slice(0, 10)
      const conversations = Math.round(20 + rand() * 40)
      const escalations = Math.round(conversations * (0.08 + rand() * 0.1))
      const resolved_by_bot = conversations - escalations
      const tool_calls = Math.round(conversations * (1.2 + rand() * 1.5))
      const input_tokens = Math.round(conversations * (180 + rand() * 120))
      const output_tokens = Math.round(conversations * (90 + rand() * 60))
      return { date, conversations, resolved_by_bot, escalations, tool_calls, input_tokens, output_tokens }
    })

    const sum = (key: keyof UsageDailyPoint) => daily.reduce((total, d) => total + (d[key] as number), 0)
    const totalConversations = sum('conversations')
    const totalResolved = sum('resolved_by_bot')

    return HttpResponse.json({
      totals: {
        conversations: totalConversations,
        resolved_by_bot: totalResolved,
        resolution_rate: Number((totalResolved / Math.max(1, totalConversations)).toFixed(3)),
        escalations: sum('escalations'),
        tool_calls: sum('tool_calls'),
        input_tokens: sum('input_tokens'),
        output_tokens: sum('output_tokens'),
      },
      daily,
    })
  }),
]
