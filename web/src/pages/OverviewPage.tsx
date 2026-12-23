import { ActivityIcon, CheckCircle2Icon, PhoneForwardedIcon, WrenchIcon } from 'lucide-react'
import * as React from 'react'
import { Link } from 'react-router-dom'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip as ChartTooltip, XAxis, YAxis } from 'recharts'

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { DateRangePicker, previousRange, rangeForPreset, type DateRangePreset } from '@/components/common/DateRangePicker'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { OnboardingChecklist } from '@/components/common/OnboardingChecklist'
import { PageHeader } from '@/components/common/PageHeader'
import { StatCard } from '@/components/common/StatCard'
import { Skeleton } from '@/components/ui/skeleton'
import { useHandoffQueue } from '@/hooks/useHandoffs'
import { useUsage } from '@/hooks/useUsage'
import { formatWaitDuration } from '@/lib/format'

/** Fractional change of `current` vs `previous`, or `null` if there's
 * nothing to compare against (avoids a misleading "+infinity%"). */
function fractionalChange(current: number, previous: number): number | null {
  if (previous === 0) return current === 0 ? 0 : null
  return (current - previous) / previous
}

function topEscalationReasons(reasons: string[], limit = 5): { reason: string; count: number }[] {
  const counts = new Map<string, number>()
  for (const reason of reasons) counts.set(reason, (counts.get(reason) ?? 0) + 1)
  return Array.from(counts.entries())
    .map(([reason, count]) => ({ reason, count }))
    .sort((a, b) => b.count - a.count)
    .slice(0, limit)
}

export function OverviewPage() {
  const [preset, setPreset] = React.useState<DateRangePreset>('14')
  const range = rangeForPreset(preset)
  const prevRange = previousRange(range)

  const usage = useUsage(range.from, range.to)
  const prevUsage = useUsage(prevRange.from, prevRange.to)
  // All open + claimed handoffs feed both "top escalation reasons" and
  // "recent handoffs" below -- there's no date-range filter on
  // `GET /v1/handoffs` (see docs/CONTRACTS.md), so this reflects the
  // current queue, not strictly the selected date range. Documented as
  // PENDING in the PR description.
  const handoffs = useHandoffQueue()

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Overview"
        description="Conversations your agent has handled, and what needed a human."
        actions={<DateRangePicker value={preset} onChange={setPreset} />}
      />

      <OnboardingChecklist />

      {usage.isLoading && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
      )}

      {usage.isError && <ErrorState message="Couldn't load usage data." onRetry={() => void usage.refetch()} />}

      {usage.data && (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard
              icon={ActivityIcon}
              label="Conversations"
              value={usage.data.totals.conversations.toLocaleString()}
              goodDirection="neutral"
              change={prevUsage.data ? fractionalChange(usage.data.totals.conversations, prevUsage.data.totals.conversations) : undefined}
            />
            <StatCard
              icon={CheckCircle2Icon}
              label="Bot resolution rate"
              value={`${Math.round(usage.data.totals.resolution_rate * 100)}%`}
              goodDirection="up"
              change={
                prevUsage.data ? fractionalChange(usage.data.totals.resolution_rate, prevUsage.data.totals.resolution_rate) : undefined
              }
            />
            <StatCard
              icon={PhoneForwardedIcon}
              label="Escalations"
              value={usage.data.totals.escalations.toLocaleString()}
              goodDirection="down"
              change={prevUsage.data ? fractionalChange(usage.data.totals.escalations, prevUsage.data.totals.escalations) : undefined}
            />
            <StatCard
              icon={WrenchIcon}
              label="Tool calls"
              value={usage.data.totals.tool_calls.toLocaleString()}
              goodDirection="neutral"
              change={prevUsage.data ? fractionalChange(usage.data.totals.tool_calls, prevUsage.data.totals.tool_calls) : undefined}
            />
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Conversations over time</CardTitle>
              <CardDescription>Resolved by bot vs. escalated to a human, per day.</CardDescription>
            </CardHeader>
            <CardContent className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={usage.data.daily} margin={{ left: 0, right: 12, top: 8, bottom: 0 }}>
                  <CartesianGrid vertical={false} className="stroke-border" />
                  <XAxis
                    dataKey="date"
                    tickFormatter={(value: string) => value.slice(5)}
                    tick={{ fontSize: 11 }}
                    stroke="var(--muted-foreground)"
                    minTickGap={24}
                  />
                  <YAxis tick={{ fontSize: 11 }} stroke="var(--muted-foreground)" allowDecimals={false} />
                  <ChartTooltip
                    contentStyle={{
                      background: 'var(--popover)',
                      border: '1px solid var(--border)',
                      borderRadius: 8,
                      fontSize: 12,
                    }}
                  />
                  <Line type="monotone" dataKey="resolved_by_bot" name="Resolved by bot" stroke="var(--success)" strokeWidth={2} dot={false} />
                  {/* Wave 3 (W3B-008): the escalated series uses the
                      secondary token per the green theme's token spec
                      ("escalated chart series" is explicitly called out
                      alongside agent messages and Send reply). */}
                  <Line type="monotone" dataKey="escalations" name="Escalations" stroke="var(--secondary)" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Top escalation reasons</CardTitle>
                <CardDescription>Across the current handoff queue.</CardDescription>
              </CardHeader>
              <CardContent>
                {handoffs.isLoading && <Skeleton className="h-40" />}
                {handoffs.isError && <ErrorState message="Couldn't load escalation reasons." onRetry={() => void handoffs.refetch()} />}
                {handoffs.data && handoffs.data.length === 0 && (
                  <EmptyState icon={CheckCircle2Icon} title="No escalations yet" />
                )}
                {handoffs.data && handoffs.data.length > 0 && (
                  <ul className="flex flex-col gap-3">
                    {topEscalationReasons(handoffs.data.map((h) => h.reason)).map(({ reason, count }) => {
                      const max = Math.max(...topEscalationReasons(handoffs.data!.map((h) => h.reason)).map((r) => r.count))
                      return (
                        <li key={reason} className="flex flex-col gap-1">
                          <div className="flex items-center justify-between gap-4 text-sm">
                            <span className="truncate">{reason}</span>
                            <span className="text-muted-foreground shrink-0 tabular-nums">{count}</span>
                          </div>
                          <div className="bg-muted h-1.5 w-full overflow-hidden rounded-full">
                            <div
                              className="bg-status-processing h-full rounded-full"
                              style={{ width: `${Math.max(6, (count / max) * 100)}%` }}
                            />
                          </div>
                        </li>
                      )
                    })}
                  </ul>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Recent handoffs</CardTitle>
                <CardDescription>Needs a human -- jump straight into the handoff inbox.</CardDescription>
              </CardHeader>
              <CardContent>
                {handoffs.isLoading && <Skeleton className="h-40" />}
                {handoffs.data && handoffs.data.filter((h) => h.status === 'open').length === 0 && (
                  <EmptyState icon={CheckCircle2Icon} title="Nothing waiting" description="New escalations will show up here." />
                )}
                {handoffs.data && handoffs.data.filter((h) => h.status === 'open').length > 0 && (
                  <ul className="flex flex-col divide-y">
                    {handoffs.data
                      .filter((h) => h.status === 'open')
                      .slice(0, 5)
                      .map((h) => (
                        <li key={h.id}>
                          <Link
                            to={`/handoffs?conversation=${h.conversation_id}`}
                            className="hover:bg-accent/40 flex items-center justify-between gap-4 rounded-md px-2 py-2.5 text-sm"
                          >
                            <div className="min-w-0">
                              <p className="truncate font-medium">{h.customer_ref ?? 'Customer'}</p>
                              <p className="text-muted-foreground truncate text-xs">{h.reason}</p>
                            </div>
                            <span className="text-muted-foreground shrink-0 text-xs tabular-nums">
                              {h.confidence !== null && `${Math.round(h.confidence * 100)}% \u00b7 `}
                              {formatWaitDuration(h.created_at)}
                            </span>
                          </Link>
                        </li>
                      ))}
                  </ul>
                )}
                <Link to="/handoffs" className="text-primary mt-3 inline-block text-sm hover:underline">
                  Go to handoff inbox &rarr;
                </Link>
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </div>
  )
}
