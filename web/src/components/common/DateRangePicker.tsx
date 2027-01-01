import { SegmentedControl } from '@/components/common/SegmentedControl'

export type DateRangePreset = '7' | '14' | '30'

export interface DateRange {
  from: string
  to: string
}

const PRESET_OPTIONS: { value: DateRangePreset; label: string }[] = [
  { value: '7', label: '7 days' },
  { value: '14', label: '14 days' },
  { value: '30', label: '30 days' },
]

export function rangeForPreset(preset: DateRangePreset, endingAt: Date = new Date()): DateRange {
  const days = Number(preset)
  const to = endingAt
  const from = new Date(to.getTime() - (days - 1) * 86_400_000)
  return { from: from.toISOString().slice(0, 10), to: to.toISOString().slice(0, 10) }
}

/** The period of equal length immediately before `range`, for "vs. previous
 * period" deltas on the stat cards. */
export function previousRange(range: DateRange): DateRange {
  const fromDate = new Date(range.from)
  const toDate = new Date(range.to)
  const spanDays = Math.round((toDate.getTime() - fromDate.getTime()) / 86_400_000) + 1
  const prevTo = new Date(fromDate.getTime() - 86_400_000)
  const prevFrom = new Date(prevTo.getTime() - (spanDays - 1) * 86_400_000)
  return { from: prevFrom.toISOString().slice(0, 10), to: prevTo.toISOString().slice(0, 10) }
}

export function DateRangePicker({
  value,
  onChange,
}: {
  value: DateRangePreset
  onChange: (preset: DateRangePreset) => void
}) {
  return <SegmentedControl label="Date range" value={value} onChange={onChange} options={PRESET_OPTIONS} />
}
