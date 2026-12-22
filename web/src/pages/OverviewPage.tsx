import { ActivityIcon, CheckCircle2Icon, PhoneForwardedIcon, WrenchIcon } from 'lucide-react'
import { Link } from 'react-router-dom'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip as ChartTooltip, XAxis, YAxis } from 'recharts'

import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { PageHeader } from '@/components/common/PageHeader'
import { Skeleton } from '@/components/ui/skeleton'
import { useUsage } from '@/hooks/useUsage'

function dateRange(days: number): { from: string; to: string } {
  const to = new Date()
  const from = new Date(to.getTime() - (days - 1) * 86_400_000)
  return { from: from.toISOString().slice(0, 10), to: to.toISOString().slice(0, 10) }
}

function UsageCard({ icon: Icon, label, value }: { icon: typeof ActivityIcon; label: string; value: string }) {
  return (
    <Card>
      <CardContent className="flex items-center gap-4 py-5">
        <div className="bg-accent text-accent-foreground flex size-10 items-center justify-center rounded-lg">
          <Icon className="size-5" aria-hidden="true" />
        </div>
        <div>
          <p className="text-muted-foreground text-xs">{label}</p>
          <p className="text-2xl font-semibold tabular-nums">{value}</p>
        </div>
      </CardContent>
    </Card>
  )
}

export function OverviewPage() {
  const { from, to } = dateRange(14)
  const usage = useUsage(from, to)

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Overview" description="Last 14 days across every conversation your agent has handled." />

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
            <UsageCard icon={ActivityIcon} label="Conversations" value={usage.data.totals.conversations.toLocaleString()} />
            <UsageCard
              icon={CheckCircle2Icon}
              label="Resolution rate"
              value={`${Math.round(usage.data.totals.resolution_rate * 100)}%`}
            />
            <UsageCard icon={PhoneForwardedIcon} label="Escalations" value={usage.data.totals.escalations.toLocaleString()} />
            <UsageCard icon={WrenchIcon} label="Tool calls" value={usage.data.totals.tool_calls.toLocaleString()} />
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
                  <Line type="monotone" dataKey="escalations" name="Escalations" stroke="var(--status-processing)" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Recent escalations</CardTitle>
              <CardDescription>Needs a human -- jump straight into the handoff inbox.</CardDescription>
            </CardHeader>
            <CardContent>
              {usage.data.recent_escalations.length === 0 ? (
                <EmptyState icon={CheckCircle2Icon} title="No activity yet" description="Escalations will show up here once customers start chatting." />
              ) : (
                <ul className="flex flex-col divide-y">
                  {usage.data.recent_escalations.map((conversation) => (
                    <li key={conversation.id} className="flex items-center justify-between gap-4 py-3 text-sm">
                      <div>
                        <Link to={`/conversations/${conversation.id}`} className="font-medium hover:underline">
                          {conversation.customer_label}
                        </Link>
                        <p className="text-muted-foreground line-clamp-1 text-xs">{conversation.last_message_preview}</p>
                      </div>
                      {conversation.handoff && (
                        <Badge variant="outline" className="shrink-0">
                          {Math.round(conversation.handoff.confidence * 100)}% confidence
                        </Badge>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </>
      )}
    </div>
  )
}
