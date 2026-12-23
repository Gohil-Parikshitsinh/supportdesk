import { describe, expect, it } from 'vitest'

import { previousRange, rangeForPreset } from '@/components/common/DateRangePicker'

describe('rangeForPreset', () => {
  it('returns an inclusive N-day range ending at the given date', () => {
    const range = rangeForPreset('7', new Date('2026-12-22T00:00:00Z'))
    expect(range).toEqual({ from: '2026-12-16', to: '2026-12-22' })
  })

  it('supports 14 and 30 day presets', () => {
    expect(rangeForPreset('14', new Date('2026-12-22T00:00:00Z')).from).toBe('2026-12-09')
    expect(rangeForPreset('30', new Date('2026-12-22T00:00:00Z')).from).toBe('2026-11-23')
  })
})

describe('previousRange', () => {
  it('returns the immediately preceding period of the same length', () => {
    const current = { from: '2026-12-16', to: '2026-12-22' }
    expect(previousRange(current)).toEqual({ from: '2026-12-09', to: '2026-12-15' })
  })
})
