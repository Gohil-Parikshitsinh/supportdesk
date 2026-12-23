/**
 * Shared formatting helpers (UI-101): relative time, Indian-grouped
 * currency and plain-English pluralisation, used anywhere a screen shows
 * a timestamp, a rupee amount or a count instead of rolling its own
 * `Date`/number formatting inline.
 */

const RELATIVE_UNITS: { limit: number; divisor: number; unit: Intl.RelativeTimeFormatUnit }[] = [
  { limit: 60, divisor: 1, unit: 'second' },
  { limit: 3600, divisor: 60, unit: 'minute' },
  { limit: 86_400, divisor: 3600, unit: 'hour' },
  { limit: 604_800, divisor: 86_400, unit: 'day' },
  { limit: 2_629_800, divisor: 604_800, unit: 'week' },
  { limit: 31_557_600, divisor: 2_629_800, unit: 'month' },
  { limit: Infinity, divisor: 31_557_600, unit: 'year' },
]

const rtf = new Intl.RelativeTimeFormat('en', { numeric: 'auto', style: 'short' })

/** "2 min ago" / "in 3 hours" / "just now". `now` is injectable for tests. */
export function formatRelativeTime(iso: string, now: Date = new Date()): string {
  const then = new Date(iso).getTime()
  const diffSeconds = Math.round((now.getTime() - then) / 1000)
  if (Math.abs(diffSeconds) < 10) return 'just now'

  for (const { limit, divisor, unit } of RELATIVE_UNITS) {
    if (Math.abs(diffSeconds) < limit) {
      const value = Math.round(diffSeconds / divisor)
      return rtf.format(-value, unit)
    }
  }
  return rtf.format(0, 'second')
}

/** Plain "Xm"/"Xh"/"Xd" duration since `iso`, for compact wait-time badges. */
export function formatWaitDuration(iso: string, now: Date = new Date()): string {
  const diffSeconds = Math.max(0, Math.round((now.getTime() - new Date(iso).getTime()) / 1000))
  if (diffSeconds < 60) return `${diffSeconds}s`
  if (diffSeconds < 3600) return `${Math.round(diffSeconds / 60)}m`
  if (diffSeconds < 86_400) return `${Math.round(diffSeconds / 3600)}h`
  return `${Math.round(diffSeconds / 86_400)}d`
}

const inrFormatter = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
})

/** `5000 -> "₹5,000"`, `500000 -> "₹5,00,000"` -- Indian digit grouping via
 * the `en-IN` locale's own number formatting, not reimplemented by hand. */
export function formatINR(amount: number): string {
  return inrFormatter.format(amount)
}

export function pluralize(count: number, singular: string, plural: string = `${singular}s`): string {
  return `${count.toLocaleString()} ${count === 1 ? singular : plural}`
}

/** Masks a customer identifier for display in the handoff customer
 * panel (UI-110) -- keeps enough of the string to recognise/search for
 * it (first 2 and last 2 characters) without showing it in full, e.g.
 * `"priya@example.com"` -> `"pr****om"`, `"+91 98765 43210"` ->
 * `"+9*********10"`. Short strings (<=4 chars) mask everything but the
 * first character so nothing meaningful leaks. */
export function maskCustomerRef(ref: string | null): string {
  if (!ref) return 'Unknown customer'
  const trimmed = ref.trim()
  if (trimmed.length <= 4) return `${trimmed[0] ?? ''}${'*'.repeat(Math.max(trimmed.length - 1, 0))}`
  const head = trimmed.slice(0, 2)
  const tail = trimmed.slice(-2)
  return `${head}${'*'.repeat(Math.min(trimmed.length - 4, 8))}${tail}`
}
