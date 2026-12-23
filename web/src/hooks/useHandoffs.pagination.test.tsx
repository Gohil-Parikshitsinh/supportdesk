import { renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { HttpResponse, http } from 'msw'
import { afterEach, describe, expect, it } from 'vitest'

import { setStoredApiKey } from '@/api/client'
import type { HandoffItem, HandoffListResponse } from '@/api/pending'
import { useHandoffQueue } from '@/hooks/useHandoffs'
import { server } from '@/mocks/server'

const KAPDA_ADMIN_KEY = 'sd_live_demo_kapda_co_0000000000'

function makeHandoff(id: string): HandoffItem {
  return {
    id,
    conversation_id: `conv-${id}`,
    reason: 'test',
    confidence: 0.5,
    summary: null,
    status: 'open',
    assigned_to: null,
    created_at: new Date().toISOString(),
    claimed_at: null,
    resolved_at: null,
    customer_ref: `+91-00000-${id}`,
    last_message_preview: null,
  }
}

const PAGE_1 = [makeHandoff('h1'), makeHandoff('h2')]
const PAGE_2 = [makeHandoff('h3')]

/** Independent of the real `HANDOFFS_PAGE_SIZE`/this tenant's seeded
 * data size -- a 2-page response regardless of the `limit` the hook
 * actually requests, so this test exercises pagination the real demo
 * data (too few seeded handoffs) can't trigger on its own. */
function stubTwoPages() {
  server.use(
    http.get('*/v1/handoffs', ({ request }) => {
      const url = new URL(request.url)
      const cursor = url.searchParams.get('cursor')
      const body: HandoffListResponse = cursor
        ? { items: PAGE_2, next_cursor: null }
        : { items: PAGE_1, next_cursor: 'h2' }
      return HttpResponse.json(body)
    }),
  )
}

function renderQueue() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return renderHook(() => useHandoffQueue(), {
    wrapper: ({ children }) => <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>,
  })
}

// W4C-004 (item 20, Wave 4 Codex finding PR #3): `useHandoffQueue` used
// to read only `page.items` from `GET /v1/handoffs` and throw away
// `next_cursor` entirely, so a tenant with more handoffs than fit in one
// page could never see the rest.
describe('useHandoffQueue pagination', () => {
  afterEach(() => {
    setStoredApiKey(null)
  })

  it('threads next_cursor through: hasNextPage is true after page 1, and fetchNextPage appends page 2', async () => {
    setStoredApiKey(KAPDA_ADMIN_KEY)
    stubTwoPages()
    const { result } = renderQueue()

    await waitFor(() => expect(result.current.data).toEqual(PAGE_1))
    expect(result.current.hasNextPage).toBe(true)

    await result.current.fetchNextPage()

    await waitFor(() => expect(result.current.data).toEqual([...PAGE_1, ...PAGE_2]))
    expect(result.current.hasNextPage).toBe(false)
  })
})
