import { describe, expect, it } from 'vitest'

import { validateConfigYaml } from '@/mocks/handlers/config'

describe('validateConfigYaml', () => {
  it('accepts a complete, valid config', () => {
    const result = validateConfigYaml(`tenant: kapda-co
tone: friendly
refund:
  max_amount_usd: 100
  requires_receipt: true
escalation:
  on_negative_sentiment: true
permitted_actions:
  - check_order_status
`)
    expect(result.valid).toBe(true)
    expect(result.errors).toHaveLength(0)
  })

  it('reports a YAML syntax error with an accurate line number', () => {
    const result = validateConfigYaml(`tenant: kapda-co
tone: friendly
refund:
  max_amount_usd: [unterminated
`)
    expect(result.valid).toBe(false)
    expect(result.errors.length).toBeGreaterThan(0)
    expect(result.errors[0]?.line).toBeGreaterThanOrEqual(3)
  })

  it('flags a missing required top-level key', () => {
    const result = validateConfigYaml(`tenant: kapda-co
tone: friendly
refund:
  max_amount_usd: 100
`)
    expect(result.valid).toBe(false)
    expect(result.errors.some((e) => e.message.includes('escalation'))).toBe(true)
    expect(result.errors.some((e) => e.message.includes('permitted_actions'))).toBe(true)
  })

  it('maps a wrong-type field to the line it appears on', () => {
    const yaml = `tenant: kapda-co
tone: friendly
refund:
  max_amount_usd: "not-a-number"
  requires_receipt: true
escalation:
  on_negative_sentiment: true
permitted_actions: []
`
    const result = validateConfigYaml(yaml)
    expect(result.valid).toBe(false)
    const error = result.errors.find((e) => e.path === '$.refund.max_amount_usd')
    expect(error).toBeDefined()
    expect(error?.line).toBe(4)
  })

  it('warns (but does not error) on auto-approving refunds without a receipt', () => {
    const result = validateConfigYaml(`tenant: kapda-co
tone: friendly
refund:
  max_amount_usd: 100
  requires_receipt: false
escalation:
  on_negative_sentiment: true
permitted_actions: []
`)
    expect(result.valid).toBe(true)
    expect(result.warnings.length).toBeGreaterThan(0)
  })
})
