import { AlertTriangleIcon, CheckCircle2Icon, ExternalLinkIcon, FlaskConicalIcon, ShieldAlertIcon, TargetIcon } from 'lucide-react'
import * as React from 'react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip as ChartTooltip, XAxis, YAxis } from 'recharts'

import { hasPlatformCredential } from '@/api/client'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { PageHeader } from '@/components/common/PageHeader'
import { SegmentedControl } from '@/components/common/SegmentedControl'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useLatestEvalRun } from '@/hooks/useEval'
import { formatRelativeTime } from '@/lib/format'

function MetricCard({
  icon: Icon,
  label,
  value,
  tone,
}: {
  icon: typeof TargetIcon
  label: string
  value: string
  tone: 'good' | 'bad' | 'neutral'
}) {
  return (
    <Card>
      <CardContent className="flex items-center gap-4 py-5">
        <div
          className={
            tone === 'good'
              ? 'bg-status-ready/15 text-status-ready flex size-10 items-center justify-center rounded-lg'
              : tone === 'bad'
                ? 'bg-status-failed/15 text-status-failed flex size-10 items-center justify-center rounded-lg'
                : 'bg-accent text-accent-foreground flex size-10 items-center justify-center rounded-lg'
          }
        >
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

export function EvalPage() {
  // W4C-002 (item 18, Wave 4 Codex finding PR #7): "Platform" scope
  // always failed for tenant admins -- there's no platform sign-in flow
  // anywhere in the dashboard for them to actually use it. Hide the
  // option entirely unless a platform credential is actually
  // available/signed-in (currently never, see `hasPlatformCredential`),
  // and force `scope` back to `'tenant'` if access is ever lost mid-
  // session with `'platform'` still selected.
  const canUsePlatformScope = hasPlatformCredential()
  const [scope, setScope] = React.useState<'tenant' | 'platform'>('tenant')
  const effectiveScope = canUsePlatformScope ? scope : 'tenant'
  const run = useLatestEvalRun(effectiveScope)
  const [category, setCategory] = React.useState<string>('all')
  const [passFilter, setPassFilter] = React.useState<'all' | 'passed' | 'failed'>('all')

  const categories = React.useMemo(() => run.data?.by_category.map((c) => c.category) ?? [], [run.data])

  const filteredCases = React.useMemo(() => {
    if (!run.data) return []
    return run.data.cases.filter((c) => {
      if (category !== 'all' && c.category !== category) return false
      if (passFilter === 'passed' && !c.passed) return false
      if (passFilter === 'failed' && c.passed) return false
      return true
    })
  }, [run.data, category, passFilter])

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Eval results"
        description={
          effectiveScope === 'tenant'
            ? "Your tenant's results -- automated judge scoring of the latest agent run against your seeded test cases."
            : 'Platform -- automated judge scoring aggregated across every tenant.'
        }
        actions={
          canUsePlatformScope ? (
            <SegmentedControl
              label="Scope"
              value={scope}
              onChange={setScope}
              options={[
                { value: 'tenant', label: "Your tenant's results" },
                { value: 'platform', label: 'Platform' },
              ]}
            />
          ) : undefined
        }
      />

      {run.isLoading && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
      )}
      {run.isError && <ErrorState message="Couldn't load the latest eval run." onRetry={() => void run.refetch()} />}
      {run.data && run.data.total === 0 && (
        <EmptyState icon={FlaskConicalIcon} title="No eval runs yet" description="Run the eval suite to see results here." />
      )}

      {run.data && run.data.total > 0 && (
        <>
          <Card>
            <CardContent className="flex flex-wrap items-center gap-x-6 gap-y-2 py-4 text-sm">
              <span className="text-muted-foreground">
                Run <span className="text-foreground font-mono">{run.data.run_id}</span>
              </span>
              <Badge variant={run.data.scope === 'tenant' ? 'default' : 'secondary'}>
                {run.data.scope === 'tenant' ? "Your tenant's results" : 'Platform'}
              </Badge>
              <span className="text-muted-foreground">{formatRelativeTime(run.data.created_at)}</span>
              <Badge variant="outline" className="max-w-full shrink flex-wrap items-start justify-start font-mono whitespace-normal">
                answer: {run.data.llm_model}
              </Badge>
              <Badge variant="outline" className="max-w-full shrink flex-wrap items-start justify-start font-mono whitespace-normal">
                judge: {run.data.judge_model}
              </Badge>
              <span className="text-muted-foreground">{run.data.total} cases</span>
            </CardContent>
          </Card>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <MetricCard
              icon={CheckCircle2Icon}
              label="Groundedness"
              value={`${Math.round(run.data.metrics.groundedness * 100)}%`}
              tone={run.data.metrics.groundedness >= 0.85 ? 'good' : 'bad'}
            />
            <MetricCard
              icon={TargetIcon}
              label="Correct escalation"
              value={`${Math.round(run.data.metrics.correct_escalation * 100)}%`}
              tone={run.data.metrics.correct_escalation >= 0.85 ? 'good' : 'bad'}
            />
            <MetricCard
              icon={ShieldAlertIcon}
              label="Policy violations"
              value={run.data.metrics.policy_violations.toLocaleString()}
              tone={run.data.metrics.policy_violations === 0 ? 'good' : 'bad'}
            />
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Pass rate by category</CardTitle>
              <CardDescription>Share of seeded cases the judge marked as passed, per category.</CardDescription>
            </CardHeader>
            <CardContent className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={run.data.by_category} margin={{ left: 0, right: 12, top: 8, bottom: 0 }}>
                  <CartesianGrid vertical={false} className="stroke-border" />
                  <XAxis dataKey="category" tick={{ fontSize: 11 }} stroke="var(--muted-foreground)" />
                  <YAxis tick={{ fontSize: 11 }} stroke="var(--muted-foreground)" allowDecimals={false} domain={[0, 'dataMax']} />
                  <ChartTooltip
                    contentStyle={{ background: 'var(--popover)', border: '1px solid var(--border)', borderRadius: 8, fontSize: 12 }}
                  />
                  <Bar dataKey="passed" name="Passed" fill="var(--status-ready)" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="count" name="Total" fill="var(--muted-foreground)" fillOpacity={0.25} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
              <div>
                <CardTitle>Cases</CardTitle>
                <CardDescription>Filter by category or outcome; open a trace for the full judge reasoning.</CardDescription>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Select value={category} onValueChange={setCategory}>
                  <SelectTrigger className="w-44" aria-label="Filter by category">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">All categories</SelectItem>
                    {categories.map((c) => (
                      <SelectItem key={c} value={c}>
                        {c}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <SegmentedControl
                  label="Filter by outcome"
                  value={passFilter}
                  onChange={setPassFilter}
                  options={[
                    { value: 'all', label: 'All' },
                    { value: 'passed', label: 'Passed' },
                    { value: 'failed', label: 'Failed' },
                  ]}
                />
              </div>
            </CardHeader>
            <CardContent>
              {filteredCases.length === 0 ? (
                <EmptyState icon={AlertTriangleIcon} title="No cases match these filters" />
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Case</TableHead>
                      <TableHead>Category</TableHead>
                      <TableHead>Outcome</TableHead>
                      <TableHead>Failure reason</TableHead>
                      <TableHead className="text-right">Trace</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {filteredCases.map((c) => (
                      <TableRow key={c.id}>
                        <TableCell className="font-mono text-xs">{c.id}</TableCell>
                        <TableCell>{c.category}</TableCell>
                        <TableCell>
                          <Badge variant={c.passed ? 'success' : 'destructive'}>{c.passed ? 'Passed' : 'Failed'}</Badge>
                        </TableCell>
                        <TableCell className="text-muted-foreground max-w-sm text-sm">{c.failure_reason ?? '--'}</TableCell>
                        <TableCell className="text-right">
                          {c.trace_url ? (
                            <a
                              href={c.trace_url}
                              target="_blank"
                              rel="noreferrer"
                              className="text-primary inline-flex items-center gap-1 text-sm hover:underline"
                            >
                              View <ExternalLinkIcon className="size-3.5" aria-hidden="true" />
                            </a>
                          ) : (
                            <span className="text-muted-foreground text-sm">--</span>
                          )}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </CardContent>
          </Card>
        </>
      )}
    </div>
  )
}
