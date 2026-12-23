import { afterEach, describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'

import { server } from '@/mocks/server'
import { pendingRequest } from '@/api/pendingClient'

// W4C-001 (item 16, pendingClient.ts:43): `new URL(path, API_BASE_URL)`
// threw when `VITE_API_BASE_URL` was an empty string (a same-origin
// production deployment), instead of resolving against the page's own
// origin. Covers both the empty-base and absolute-base cases.
describe('pendingRequest base URL resolution', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
  })

  it('resolves against window.location.origin and succeeds when VITE_API_BASE_URL is empty', async () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    let capturedUrl = ''
    server.use(
      http.get(`${window.location.origin}/v1/ping`, ({ request }) => {
        capturedUrl = request.url
        return HttpResponse.json({ ok: true })
      }),
    )

    await expect(pendingRequest('/v1/ping')).resolves.toEqual({ ok: true })
    expect(capturedUrl.startsWith(window.location.origin)).toBe(true)
  })

  it('resolves against an absolute VITE_API_BASE_URL when one is configured', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'http://api.example.com:9000')
    let capturedUrl = ''
    server.use(
      http.get('http://api.example.com:9000/v1/ping', ({ request }) => {
        capturedUrl = request.url
        return HttpResponse.json({ ok: true })
      }),
    )

    await expect(pendingRequest('/v1/ping')).resolves.toEqual({ ok: true })
    expect(capturedUrl).toBe('http://api.example.com:9000/v1/ping')
  })
})
