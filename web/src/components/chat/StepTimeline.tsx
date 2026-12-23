import { VerdictBadge } from '@/components/common/StatusBadge'
import { cn } from '@/lib/utils'

import type { AgentEvent, AgentStep, Verdict } from '@/api/pending'

const STEP_LABEL: Record<AgentStep, string> = {
  guard: 'Guard',
  route: 'Route',
  retrieve: 'Retrieve',
  plan: 'Plan',
  validate: 'Validate',
  tool: 'Tool call',
  respond: 'Respond',
  handoff: 'Handoff',
}

function isVerdict(value: unknown): value is Verdict {
  return value === 'allow' || value === 'deny' || value === 'escalate'
}

/** The vertical step timeline shown beside each bot message: guard,
 * retrieve (result count), validator verdict + rule, tool call, respond,
 * handoff -- one row per `AgentEvent`, skipping `started` events (only
 * the terminal `done`/`failed` outcome of each step is shown). */
export function StepTimeline({ steps }: { steps: AgentEvent[] }) {
  const relevant = steps.filter((s) => s.status !== 'started')
  if (relevant.length === 0) return null

  return (
    <ol className="border-muted flex flex-col gap-1.5 border-l pl-3 text-xs" data-testid="step-timeline">
      {relevant.map((step, i) => (
        <li key={i} className="flex flex-wrap items-center gap-1.5">
          <span
            className={cn(
              'size-1.5 shrink-0 rounded-full',
              step.status === 'failed' ? 'bg-destructive' : 'bg-primary',
            )}
            aria-hidden="true"
          />
          <span className="font-medium">{STEP_LABEL[step.step]}</span>

          {isVerdict(step.detail.verdict) && <VerdictBadge verdict={step.detail.verdict} />}
          {typeof step.detail.rule === 'string' && (
            <span className="text-muted-foreground font-mono">{step.detail.rule}</span>
          )}
          {typeof step.detail.n_results === 'number' && (
            <span className="text-muted-foreground">{step.detail.n_results} source(s)</span>
          )}
          {step.step === 'tool' && typeof step.detail.tool === 'string' && (
            <span className="text-muted-foreground font-mono">{step.detail.tool}</span>
          )}
          {step.step === 'handoff' && typeof step.detail.reason === 'string' && (
            <span className="text-muted-foreground">{step.detail.reason}</span>
          )}
          {step.status === 'failed' && typeof step.detail.error === 'string' && (
            <span className="text-destructive">{step.detail.error}</span>
          )}
        </li>
      ))}
    </ol>
  )
}
