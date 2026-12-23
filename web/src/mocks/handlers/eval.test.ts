import { afterEach, describe, expect, it } from 'vitest'

import { setStoredApiKey } from '@/api/client'
import type { EvalRun } from '@/api/pending'
import { pendingRequest } from '@/api/pendingClient'

const KAPDA_ADMIN_KEY = 'sd_live_demo_kapda_co_0000000000'

// W4C-006 (item 22, Wave 4 Codex finding PR #3): the mock handler's
// `correct_escalation` used to be the pass rate across *every* seeded
// case, not just the ones labelled `category: 'escalation'` (the only
// two cases that actually test whether the agent escalated correctly:
// case-004 passed, case-005 failed).
describe('eval mock: correct_escalation', () => {
  afterEach(() => {
    setStoredApiKey(null)
  })

  it('is the pass rate among escalation-category cases only (1/2 = 0.5), not all categories', async () => {
    setStoredApiKey(KAPDA_ADMIN_KEY)
    const run = await pendingRequest<EvalRun>('/v1/eval/runs/latest', { query: { scope: 'tenant' } })

    const escalationCases = run.cases.filter((c) => c.category === 'escalation')
    expect(escalationCases).toHaveLength(2)
    const expectedRate = escalationCases.filter((c) => c.passed).length / escalationCases.length
    expect(expectedRate).toBe(0.5)

    expect(run.metrics.correct_escalation).toBe(0.5)

    // The bug computed this as the pass rate across *every* category
    // (7 of 10 cases passed overall) -- make sure that's not what we got.
    const overallRate = run.cases.filter((c) => c.passed).length / run.cases.length
    expect(run.metrics.correct_escalation).not.toBe(Number(overallRate.toFixed(2)))
  })
})
