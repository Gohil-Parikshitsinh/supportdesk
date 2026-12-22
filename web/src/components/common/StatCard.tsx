import { MinusIcon, TrendingDownIcon, TrendingUpIcon } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

import { Card, CardContent } from '@/components/ui/card'
import { cn } from '@/lib/utils'

function Delta({ change, goodDirection }: { change: number | null; goodDirection: 'up' | 'down' | 'neutral' }) {
  if (change === null) return null
  if (Math.abs(change) < 0.005) {
    return (
      <span className="text-muted-foreground inline-flex items-center gap-1 text-xs">
        <MinusIcon className="size-3" aria-hidden="true" /> flat
      </span>
    )
  }
  const isUp = change > 0
  // A plain volume metric (conversations, tool calls) has no inherent
  // "good" direction -- more conversations isn't necessarily bad, fewer
  // isn't necessarily good -- so it stays neutral-coloured rather than
  // painting one direction red, matching StatCard's own doc comment on
  // `goodDirection`.
  const isGood = goodDirection === 'neutral' ? null : isUp === (goodDirection === 'up')
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 text-xs font-medium tabular-nums',
        isGood === null ? 'text-muted-foreground' : isGood ? 'text-status-ready' : 'text-status-failed',
      )}
    >
      {isUp ? <TrendingUpIcon className="size-3" aria-hidden="true" /> : <TrendingDownIcon className="size-3" aria-hidden="true" />}
      {Math.abs(Math.round(change * 100))}% vs previous period
    </span>
  )
}

export function StatCard({
  icon: Icon,
  label,
  value,
  change,
  goodDirection = 'up',
}: {
  icon: LucideIcon
  label: string
  value: string
  /** Fractional change vs. the previous period (0.12 = +12%), or `null`
   * while it's still loading / unavailable. */
  change?: number | null
  /** Which direction counts as "good" for this metric's colour --
   * `'neutral'` for a plain volume count that isn't inherently good or
   * bad either way (e.g. conversations, tool calls). */
  goodDirection?: 'up' | 'down' | 'neutral'
}) {
  return (
    <Card>
      <CardContent className="flex items-center gap-4 py-5">
        <div className="bg-accent text-accent-foreground flex size-10 shrink-0 items-center justify-center rounded-lg">
          <Icon className="size-5" aria-hidden="true" />
        </div>
        <div className="min-w-0">
          <p className="text-muted-foreground text-xs">{label}</p>
          <p className="text-2xl font-semibold tabular-nums">{value}</p>
          {change !== undefined && <Delta change={change} goodDirection={goodDirection} />}
        </div>
      </CardContent>
    </Card>
  )
}
