import { act, renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { useChatSocket } from '@/hooks/useChatSocket'

// FIX-003: `message.final` must *replace* the in-flight streaming bubble
// (built up from `agent.step`/`message.delta` events), never leave it
// behind alongside the final bubble. Forces the hook onto its
// `MockChatSocket` path (same realistic agent.step -> message.delta x N
// -> message.final event sequence a real backend turn produces, see
// src/lib/mockChatSocket.ts) so the exact event timing that triggered
// the bug is reproduced, without a real network connection.
vi.mock('@/lib/mockFlags', () => ({
  mocksEnabledFor: () => true,
  mocksEnabled: () => true,
}))

describe('useChatSocket', () => {
  it('replaces the streaming bubble with message.final, producing exactly one assistant message', async () => {
    const { result } = renderHook(() => useChatSocket())

    await waitFor(() => expect(result.current.status).toBe('open'))

    act(() => {
      result.current.sendMessage('hello there')
    })

    // Not asserting on the transient `streaming: true` bubble here: the
    // mock socket's events now fire back-to-back (see mockChatSocket.ts,
    // FIX-003) to match the real backend's timing, so the whole sequence
    // can complete before this test's own `waitFor` polls once -- racing
    // against that intermediate state would make the test itself flaky,
    // not the product. The regression this guards (the duplicate-bubble
    // bug) shows up in the *end* state below regardless: the broken code
    // left two assistant messages (stale streaming + final), not one.

    // Once the mock socket's full sequence (agent.step x N, message.delta
    // x N, message.final) has played out, there must be exactly one
    // assistant message left -- the final one, not the streaming one
    // plus the final one.
    await waitFor(
      () => {
        const assistantMessages = result.current.messages.filter((m) => m.role === 'assistant')
        expect(assistantMessages.length).toBe(1)
        expect(assistantMessages[0]?.streaming).toBeUndefined()
      },
      { timeout: 3_000 },
    )

    const assistantMessages = result.current.messages.filter((m) => m.role === 'assistant')
    expect(assistantMessages).toHaveLength(1)
    expect(result.current.messages).toHaveLength(2) // one user + one assistant
    expect(assistantMessages[0]?.content.length).toBeGreaterThan(0)
  })
})
