import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import { HttpResponse, http } from 'msw'
import type * as React from 'react'
import { beforeEach, describe, expect, it } from 'vitest'

import { setStoredApiKey } from '@/api/client'
import { useDeleteDocument, useDocuments } from '@/hooks/useDocuments'
import { server } from '@/mocks/server'

// Built once per test (NOT inside the wrapper component body, which
// React re-invokes on every render -- that would hand out a fresh
// QueryClient, and so a fresh empty cache, on every state change).
function makeWrapper() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return function wrapper({ children }: { children: React.ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  }
}

// NOTE: a real multipart/FormData upload (`useUploadDocument`) is
// exercised by the Playwright smoke test against a real browser
// instead of here. jsdom's own File/Blob implementation cannot survive
// a round trip through MSW's Node request interceptor (a reported
// jsdom/undici incompatibility: `FormData.forEach` on a jsdom Blob
// throws deep inside the interceptor's own request-recording step,
// before any handler runs) -- unrelated to this app's own code, and not
// worth working around with a less faithful upload path here.

describe('useDocuments', () => {
  beforeEach(() => {
    setStoredApiKey('sd_live_demo_kapda_co_0000000000')
  })

  it('lists the seeded documents for the signed-in tenant', async () => {
    const { result } = renderHook(() => useDocuments(), { wrapper: makeWrapper() })

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(result.current.data?.length).toBeGreaterThan(0)
    expect(result.current.data?.some((d) => d.filename.includes('Refund'))).toBe(true)
  })

  it('polls while a document is processing, and stops once every document has settled', async () => {
    let callCount = 0
    server.use(
      http.get('*/v1/documents', () => {
        callCount += 1
        // First two reads: still processing. From the third read on:
        // settled -- this is what should make refetchInterval stop.
        const status = callCount <= 2 ? 'processing' : 'ready'
        return HttpResponse.json([
          {
            id: 'doc_1',
            filename: 'Policy.pdf',
            status,
            size_bytes: 1000,
            pages: status === 'ready' ? 2 : null,
            chunk_count: status === 'ready' ? 10 : null,
            error: null,
            created_at: new Date().toISOString(),
          },
        ])
      }),
    )

    const { result } = renderHook(() => useDocuments(), { wrapper: makeWrapper() })

    await waitFor(() => expect(result.current.data?.[0]?.status).toBe('processing'))
    await waitFor(() => expect(result.current.data?.[0]?.status).toBe('ready'), { timeout: 5_000 })

    const settledCallCount = callCount
    // Give the interval a couple more ticks' worth of time; since the
    // document is now 'ready', refetchInterval should have gone back to
    // `false` and no further GETs should happen.
    await new Promise((resolve) => setTimeout(resolve, 3_500))
    expect(callCount).toBe(settledCallCount)
  }, 10_000)

  it('removes a document from the list on delete', async () => {
    const { result } = renderHook(
      () => ({ documents: useDocuments(), deleteDocument: useDeleteDocument() }),
      { wrapper: makeWrapper() },
    )

    await waitFor(() => expect(result.current.documents.isSuccess).toBe(true))
    const target = result.current.documents.data?.[0]
    expect(target).toBeDefined()

    result.current.deleteDocument.mutate(target!.id)

    await waitFor(() => expect(result.current.deleteDocument.isSuccess).toBe(true))
    await waitFor(() => {
      expect(result.current.documents.data?.some((d) => d.id === target!.id)).toBe(false)
    })
  })
})
