import { renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { setStoredApiKey } from '@/api/client'
import { useHandoffsLiveSocket } from '@/hooks/useHandoffs'

// W4C-001 (item 16, useHandoffs.ts's `wsBaseUrl`): same pattern as
// useChatSocket.ts/pendingClient.ts -- `new URL('/v1/handoffs/ws',
// wsBaseUrl())` threw when `VITE_API_BASE_URL` was empty, since
// `wsBaseUrl()` returned `''` unchanged. The real `WebSocket`
// constructor is stubbed so no network connection is attempted; we only
// assert on the URL it was constructed with.
class FakeWebSocket {
  static instances: FakeWebSocket[] = []
  url: string
  constructor(url: string | URL) {
    this.url = url.toString()
    FakeWebSocket.instances.push(this)
  }
  addEventListener() {}
  removeEventListener() {}
  close() {}
}

describe('useHandoffsLiveSocket URL resolution', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.unstubAllGlobals()
    FakeWebSocket.instances = []
    setStoredApiKey(null)
  })

  it('never throws and resolves against window.location.origin when VITE_API_BASE_URL is empty', () => {
    setStoredApiKey('test-key')
    vi.stubEnv('VITE_API_BASE_URL', '')
    vi.stubGlobal('WebSocket', FakeWebSocket)

    expect(() => renderHook(() => useHandoffsLiveSocket(() => {}))).not.toThrow()

    expect(FakeWebSocket.instances).toHaveLength(1)
    const url = new URL(FakeWebSocket.instances[0]!.url)
    expect(url.protocol).toBe('ws:')
    expect(url.host).toBe(window.location.host)
    expect(url.pathname).toBe('/v1/handoffs/ws')
    expect(url.searchParams.get('key')).toBe('test-key')
  })

  it('uses an absolute VITE_API_BASE_URL (and derives wss: from https:) when one is configured', () => {
    setStoredApiKey('test-key')
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com')
    vi.stubGlobal('WebSocket', FakeWebSocket)

    renderHook(() => useHandoffsLiveSocket(() => {}))

    expect(FakeWebSocket.instances).toHaveLength(1)
    const url = new URL(FakeWebSocket.instances[0]!.url)
    expect(url.protocol).toBe('wss:')
    expect(url.host).toBe('api.example.com')
    expect(url.pathname).toBe('/v1/handoffs/ws')
  })
})
