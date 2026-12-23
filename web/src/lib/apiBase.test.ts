import { afterEach, describe, expect, it, vi } from 'vitest'

import { resolveApiBaseUrl, resolveWsBaseUrl } from '@/lib/apiBase'

// W4C-001 (item 16): an empty/unset `VITE_API_BASE_URL` must resolve
// against the page's own origin, never be handed to `new URL(path, base)`
// as `''` (which throws `TypeError: Invalid URL`), and the ws/wss scheme
// must be derived from that origin's own protocol, not hardcoded.
describe('resolveApiBaseUrl / resolveWsBaseUrl', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
  })

  it('falls back to window.location.origin when VITE_API_BASE_URL is empty', () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    expect(resolveApiBaseUrl()).toBe(window.location.origin)
  })

  it('falls back to http://localhost:8000 when VITE_API_BASE_URL is unset (matches web/Dockerfile\'s dev default)', () => {
    vi.stubEnv('VITE_API_BASE_URL', undefined)
    expect(resolveApiBaseUrl()).toBe('http://localhost:8000')
  })

  it('uses the configured absolute base URL when one is set', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'http://api.example.com:9000')
    expect(resolveApiBaseUrl()).toBe('http://api.example.com:9000')
  })

  it('never throws constructing a URL from the empty-base fallback', () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    expect(() => new URL('/v1/chat/ws', resolveApiBaseUrl())).not.toThrow()
  })

  it('derives ws: from the empty-base fallback (http: origin in jsdom)', () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    expect(resolveWsBaseUrl()).toBe(window.location.origin.replace(/^http/, 'ws'))
    expect(resolveWsBaseUrl().startsWith('ws:')).toBe(true)
  })

  it('derives wss: from an absolute https base, ws: from an absolute http base', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com')
    expect(resolveWsBaseUrl()).toBe('wss://api.example.com')

    vi.stubEnv('VITE_API_BASE_URL', 'http://api.example.com')
    expect(resolveWsBaseUrl()).toBe('ws://api.example.com')
  })
})
