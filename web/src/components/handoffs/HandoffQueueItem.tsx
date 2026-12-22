import { cn } from '@/lib/utils'
import { formatWaitDuration } from '@/lib/format'

import type { HandoffItem } from '@/api/pending'

export function HandoffQueueItem({
  handoff,
  selected,
  onSelect,
}: {
  handoff: HandoffItem
  selected: boolean
  onSelect: () => void
}) {
  return (
    <li>
      <button
        type="button"
        onClick={onSelect}
        aria-current={selected}
        className={cn(
          'focus-visible:ring-ring w-full rounded-md px-2.5 py-2.5 text-left text-sm transition-colors focus-visible:ring-2 focus-visible:outline-none',
          selected ? 'bg-accent text-accent-foreground' : 'hover:bg-accent/40',
        )}
      >
        <div className="flex items-center justify-between gap-2">
          <p className="truncate font-medium">{handoff.customer_ref ?? 'Customer'}</p>
          <span className="text-muted-foreground shrink-0 text-xs tabular-nums" title="Waiting since">
            {formatWaitDuration(handoff.created_at)}
          </span>
        </div>
        <p className="text-muted-foreground mt-0.5 truncate text-xs">{handoff.reason}</p>
        <div className="mt-1.5 flex items-center gap-2">
          {handoff.confidence !== null && (
            <span className="bg-muted text-muted-foreground inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-medium tabular-nums">
              {Math.round(handoff.confidence * 100)}% confidence
            </span>
          )}
          {handoff.status === 'claimed' && handoff.assigned_to && (
            <span className="text-muted-foreground truncate text-[10px]">with {handoff.assigned_to}</span>
          )}
        </div>
      </button>
    </li>
  )
}
