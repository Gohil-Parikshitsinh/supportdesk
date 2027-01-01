import { renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { useChatSocket } from '@/hooks/useChatSocket'

// W4C-001 (item 16, useChatSocket.ts:29): `createSocket` built
// `new URL('/v1/chat/ws', API_BASE_URL.replace(/^http/, 'ws'))`, which
// threw when `VITE_API_BASE_URL` was empty. This file deliberately does
// *not* mock `@/lib/mockFlags` (unlike useChatSocket.test.tsx), so the
// hook takes its real-`WebSocket` branch -- the one the bug was in --
// without mocks enabled. The real `WebSocket` constructor is stubbed so
// no network connection is attempted; we only assert on the URL it was
// constructed with.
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
  send() {}
}

describe('useChatSocket real-WebSocket URL resolution', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.unstubAllGlobals()
    FakeWebSocket.instances = []
  })

  it('never throws and resolves against window.location.origin when VITE_API_BASE_URL is empty', () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    vi.stubGlobal('WebSocket', FakeWebSocket)

    expect(() => renderHook(() => useChatSocket())).not.toThrow()

    expect(FakeWebSocket.instances).toHaveLength(1)
    const url = new URL(FakeWebSocket.instances[0]!.url)
    expect(url.protocol).toBe('ws:')
    expect(url.host).toBe(window.location.host)
    expect(url.pathname).toBe('/v1/chat/ws')
  })

  it('uses an absolute VITE_API_BASE_URL (and derives wss: from https:) when one is configured', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com')
    vi.stubGlobal('WebSocket', FakeWebSocket)

    renderHook(() => useChatSocket())

    expect(FakeWebSocket.instances).toHaveLength(1)
    const url = new URL(FakeWebSocket.instances[0]!.url)
    expect(url.protocol).toBe('wss:')
    expect(url.host).toBe('api.example.com')
    expect(url.pathname).toBe('/v1/chat/ws')
  })
})
