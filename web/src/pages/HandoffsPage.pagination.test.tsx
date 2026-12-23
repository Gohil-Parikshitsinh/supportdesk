import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HttpResponse, http } from 'msw'
import { afterEach, describe, expect, it } from 'vitest'

import { setStoredApiKey } from '@/api/client'
import type { HandoffItem, HandoffListResponse } from '@/api/pending'
import { HandoffsPage } from '@/pages/HandoffsPage'
import { server } from '@/mocks/server'
import { renderWithProviders } from '@/test/renderWithProviders'

const KAPDA_ADMIN_KEY = 'sd_live_demo_kapda_co_0000000000'

function makeHandoff(id: string, customerRef: string): HandoffItem {
  return {
    id,
    conversation_id: `conv-${id}`,
    reason: 'billing_question',
    confidence: 0.4,
    summary: `Summary for ${id}`,
    status: 'open',
    assigned_to: null,
    created_at: new Date().toISOString(),
    claimed_at: null,
    resolved_at: null,
    customer_ref: customerRef,
    last_message_preview: null,
  }
}

const PAGE_1 = [makeHandoff('page1-a', '+91-11111-00001'), makeHandoff('page1-b', '+91-11111-00002')]
const PAGE_2 = [makeHandoff('page2-a', '+91-22222-00001')]

function stubTwoPages() {
  server.use(
    http.get('*/v1/handoffs', ({ request }) => {
      const url = new URL(request.url)
      const cursor = url.searchParams.get('cursor')
      const body: HandoffListResponse = cursor
        ? { items: PAGE_2, next_cursor: null }
        : { items: PAGE_1, next_cursor: 'page1-b' }
      return HttpResponse.json(body)
    }),
  )
}

// W4C-004 (item 20, Wave 4 Codex finding PR #3): `useHandoffQueue` only
// ever showed the first page -- this exercises the "Load more" button
// `HandoffsPage` now renders when there's a `next_cursor`.
describe('HandoffsPage pagination ("Load more")', () => {
  afterEach(() => {
    setStoredApiKey(null)
  })

  it('shows a "Load more" button when there is a next page, and loads it in on click', async () => {
    const user = userEvent.setup()
    setStoredApiKey(KAPDA_ADMIN_KEY)
    stubTwoPages()
    renderWithProviders(<HandoffsPage />, { route: '/handoffs' })

    await waitFor(() => expect(screen.getByText('+91-11111-00002')).toBeInTheDocument())
    expect(screen.queryByText('+91-22222-00001')).not.toBeInTheDocument()

    const loadMore = screen.getByRole('button', { name: /^load more$/i })
    await user.click(loadMore)

    await waitFor(() => expect(screen.getByText('+91-22222-00001')).toBeInTheDocument())
    // Both pages' items stay visible -- "load more" appends, it doesn't replace.
    expect(screen.getByText('+91-11111-00002')).toBeInTheDocument()
    // No next_cursor after page 2 -- the button is gone.
    expect(screen.queryByRole('button', { name: /^load more$/i })).not.toBeInTheDocument()
  })
})
