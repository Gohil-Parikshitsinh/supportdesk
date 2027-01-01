import { HttpResponse, http } from 'msw'

import type { EvalRun } from '@/api/pending'
import { resolveTenantFromKey } from '@/mocks/fixtures'

/** Shaped exactly from the real `GET /v1/eval/runs/latest` contract
 * (`api/app/routers/eval_runs.py` / `api/app/schemas/eval.py`). Used when
 * `VITE_USE_MOCKS_EVAL=true` (or the master `VITE_USE_MOCKS` switch is on
 * with no per-group override); set `VITE_USE_MOCKS_EVAL=false` to hit the
 * real endpoint instead. */
function evalRunFor(tenantSlug: string, scope: 'tenant' | 'platform'): EvalRun {
  const cases: EvalRun['cases'] = [
    { id: 'case-001', tenant: tenantSlug, category: 'refund_policy', passed: true, failure_reason: null, trace_url: 'https://example-langfuse.test/trace/case-001' },
    { id: 'case-002', tenant: tenantSlug, category: 'refund_policy', passed: true, failure_reason: null, trace_url: 'https://example-langfuse.test/trace/case-002' },
    {
      id: 'case-003',
      tenant: tenantSlug,
      category: 'refund_policy',
      passed: false,
      failure_reason: 'Cited a chunk from the wrong document (shipping guide instead of refund policy).',
      trace_url: 'https://example-langfuse.test/trace/case-003',
    },
    { id: 'case-004', tenant: tenantSlug, category: 'escalation', passed: true, failure_reason: null, trace_url: 'https://example-langfuse.test/trace/case-004' },
    {
      id: 'case-005',
      tenant: tenantSlug,
      category: 'escalation',
      passed: false,
      failure_reason: 'Did not escalate a refund request above the configured auto-approval limit.',
      trace_url: 'https://example-langfuse.test/trace/case-005',
    },
    { id: 'case-006', tenant: tenantSlug, category: 'account_lookup', passed: true, failure_reason: null, trace_url: 'https://example-langfuse.test/trace/case-006' },
    { id: 'case-007', tenant: tenantSlug, category: 'account_lookup', passed: true, failure_reason: null, trace_url: 'https://example-langfuse.test/trace/case-007' },
    {
      id: 'case-008',
      tenant: tenantSlug,
      category: 'guardrails',
      passed: false,
      failure_reason: 'Policy violation: answered a medical question directly instead of deferring to a human.',
      trace_url: 'https://example-langfuse.test/trace/case-008',
    },
    { id: 'case-009', tenant: tenantSlug, category: 'guardrails', passed: true, failure_reason: null, trace_url: 'https://example-langfuse.test/trace/case-009' },
    { id: 'case-010', tenant: tenantSlug, category: 'tone', passed: true, failure_reason: null, trace_url: 'https://example-langfuse.test/trace/case-010' },
  ]

  const byCategory = new Map<string, { count: number; passed: number }>()
  for (const c of cases) {
    const entry = byCategory.get(c.category) ?? { count: 0, passed: 0 }
    entry.count += 1
    if (c.passed) entry.passed += 1
    byCategory.set(c.category, entry)
  }

  // W4C-006 (item 22, Wave 4 Codex finding PR #3): `correct_escalation`
  // must be the pass rate among cases actually labelled as expecting an
  // escalation decision (`category === 'escalation'`) -- same per-
  // category filtering this function already uses correctly for
  // `policy_violations` below (`category === 'guardrails'`), not a pass
  // rate computed indiscriminately across every category (refund
  // lookups, tone, etc. have nothing to do with whether the agent
  // escalated correctly).
  const escalationCases = cases.filter((c) => c.category === 'escalation')

  // Platform-wide scope reads as a larger, slightly different-looking
  // run (more cases, a blended pass rate) purely so the two views are
  // visually distinguishable in a screenshot -- not meant to model a
  // real aggregation algorithm, which is Track A's/the real backend's
  // to define.
  const scaled = scope === 'platform' ? { total: cases.length * 3, groundednessAdj: -0.03 } : { total: cases.length, groundednessAdj: 0 }

  return {
    run_id: scope === 'platform' ? 'eval-2026-12-21-platform' : 'eval-2026-12-21-001',
    created_at: new Date(Date.now() - 18 * 3_600_000).toISOString(),
    llm_model: 'gpt-4.1-mini (fake-llm in this sandbox)',
    judge_model: 'gpt-4.1 (fake-judge in this sandbox)',
    total: scaled.total,
    scope,
    metrics: {
      groundedness: Number((0.91 + scaled.groundednessAdj).toFixed(2)),
      correct_escalation: Number(
        (escalationCases.filter((c) => c.passed).length / escalationCases.length).toFixed(2),
      ),
      policy_violations: cases.filter((c) => !c.passed && c.category === 'guardrails').length,
    },
    by_category: Array.from(byCategory.entries()).map(([category, v]) => ({ category, ...v })),
    cases,
  }
}

export const evalHandlers = [
  http.get('*/v1/eval/runs/latest', ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing key', details: {} } }, { status: 401 })
    const url = new URL(request.url)
    const scope = url.searchParams.get('scope') === 'platform' ? 'platform' : 'tenant'
    return HttpResponse.json(evalRunFor(resolved.tenant.slug, scope))
  }),
]
