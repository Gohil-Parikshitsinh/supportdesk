import { VerdictBadge } from '@/components/common/StatusBadge'
import { formatINR } from '@/lib/format'

import type { ActionCall } from '@/api/pending'

function formatArgValue(key: string, value: unknown): string {
  if (typeof value === 'number' && key.toLowerCase().endsWith('_inr')) return formatINR(value)
  if (typeof value === 'object' && value !== null) return JSON.stringify(value)
  return String(value)
}

export function ActionCallCard({ action }: { action: ActionCall }) {
  const args = Object.entries(action.args)
  return (
    <div className="bg-muted/50 rounded-md border px-3 py-2 text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono font-medium">{action.tool_name}</span>
        <VerdictBadge verdict={action.verdict} />
      </div>
      {args.length > 0 && (
        <dl className="text-muted-foreground mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5 font-mono">
          {args.map(([key, value]) => (
            <div key={key} className="inline-flex gap-1">
              <dt>{key}:</dt>
              <dd className="text-foreground tabular-nums">{formatArgValue(key, value)}</dd>
            </div>
          ))}
        </dl>
      )}
      <p className="text-muted-foreground mt-1">{action.reason}</p>
      {action.result_summary && <p className="text-muted-foreground mt-1 italic">{action.result_summary}</p>}
    </div>
  )
}
