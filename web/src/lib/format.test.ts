import { describe, expect, it } from 'vitest'

import { formatINR, formatRelativeTime, formatWaitDuration, pluralize } from '@/lib/format'

describe('formatRelativeTime', () => {
  const now = new Date('2026-12-22T12:00:00Z')

  it('says "just now" for anything under 10 seconds', () => {
    expect(formatRelativeTime(new Date('2026-12-22T11:59:55Z').toISOString(), now)).toBe('just now')
  })

  it('formats minutes ago', () => {
    expect(formatRelativeTime(new Date('2026-12-22T11:58:00Z').toISOString(), now)).toBe('2 min. ago')
  })

  it('formats hours ago', () => {
    expect(formatRelativeTime(new Date('2026-12-22T09:00:00Z').toISOString(), now)).toBe('3 hr. ago')
  })

  it('formats days ago', () => {
    expect(formatRelativeTime(new Date('2026-12-20T12:00:00Z').toISOString(), now)).toBe('2 days ago')
  })
})

describe('formatWaitDuration', () => {
  const now = new Date('2026-12-22T12:00:00Z')

  it('shows seconds under a minute', () => {
    expect(formatWaitDuration(new Date('2026-12-22T11:59:30Z').toISOString(), now)).toBe('30s')
  })

  it('shows minutes under an hour', () => {
    expect(formatWaitDuration(new Date('2026-12-22T11:45:00Z').toISOString(), now)).toBe('15m')
  })

  it('shows hours under a day', () => {
    expect(formatWaitDuration(new Date('2026-12-22T09:00:00Z').toISOString(), now)).toBe('3h')
  })

  it('never goes negative for a future timestamp', () => {
    expect(formatWaitDuration(new Date('2026-12-22T12:05:00Z').toISOString(), now)).toBe('0s')
  })
})

describe('formatINR', () => {
  it('groups digits the Indian way (lakh/crore), not thousands', () => {
    expect(formatINR(5000)).toBe('\u20b95,000')
    expect(formatINR(500000)).toBe('\u20b95,00,000')
    expect(formatINR(12345678)).toBe('\u20b91,23,45,678')
  })

  it('has no decimal places for whole rupee amounts', () => {
    expect(formatINR(0)).toBe('\u20b90')
  })
})

describe('pluralize', () => {
  it('uses the singular for exactly one', () => {
    expect(pluralize(1, 'case')).toBe('1 case')
  })

  it('uses the plural otherwise', () => {
    expect(pluralize(0, 'case')).toBe('0 cases')
    expect(pluralize(5, 'case')).toBe('5 cases')
  })

  it('accepts an irregular plural', () => {
    expect(pluralize(2, 'reply', 'replies')).toBe('2 replies')
  })
})
