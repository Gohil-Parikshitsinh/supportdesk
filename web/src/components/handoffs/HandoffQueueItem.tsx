import { cn } from '@/lib/utils'
import { formatWaitDuration } from '@/lib/format'

import type { HandoffItem } from '@/api/pending'

function initialsFor(ref: string | null): string {
  if (!ref) return '?'
  const parts = ref.trim().split(/\s+/).filter(Boolean)
  if (parts.length >= 2) return (parts[0]![0]! + parts[1]![0]!).toUpperCase()
  return ref.slice(0, 2).toUpperCase()
}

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
          'focus-visible:ring-ring w-full border-l-[3px] px-2.5 py-2.5 text-left text-sm transition-colors focus-visible:ring-2 focus-visible:outline-none',
          selected ? 'bg-row-selected border-l-primary' : 'hover:bg-accent/40 border-l-transparent',
        )}
      >
        <div className="flex items-start gap-2.5">
          <span
            className="bg-primary-tint text-primary flex size-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold"
            aria-hidden="true"
          >
            {initialsFor(handoff.customer_ref)}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between gap-2">
              <p className="truncate font-medium">{handoff.customer_ref ?? 'Customer'}</p>
              <span className="text-muted-foreground shrink-0 text-xs tabular-nums" title="Waiting since">
                {formatWaitDuration(handoff.created_at)}
              </span>
            </div>
            <p className="text-muted-foreground mt-0.5 truncate text-xs">{handoff.last_message_preview}</p>
            <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
              <span className="bg-warning-tint text-warning max-w-40 truncate rounded px-1.5 py-0.5 text-[10px] font-medium" title={handoff.reason}>
                {handoff.reason}
              </span>
              {handoff.confidence !== null && (
                <span className="bg-muted text-muted-foreground inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-medium tabular-nums">
                  {Math.round(handoff.confidence * 100)}% confidence
                </span>
              )}
              {handoff.status === 'claimed' && handoff.assigned_to && (
                <span className="text-muted-foreground truncate text-[10px]">with {handoff.assigned_to}</span>
              )}
            </div>
          </div>
        </div>
      </button>
    </li>
  )
}
