import { VerdictBadge } from '@/components/common/StatusBadge'

import type { ActionCall } from '@/api/pending'

export function ActionCallCard({ action }: { action: ActionCall }) {
  return (
    <div className="bg-muted/50 rounded-md border px-3 py-2 text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono font-medium">{action.tool_name}</span>
        <VerdictBadge verdict={action.verdict} />
      </div>
      <p className="text-muted-foreground mt-1">{action.reason}</p>
    </div>
  )
}
