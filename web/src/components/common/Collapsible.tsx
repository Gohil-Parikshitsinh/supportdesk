import { ChevronDownIcon } from 'lucide-react'
import type * as React from 'react'

/** A plain native `<details>`/`<summary>` disclosure -- accessible
 * (keyboard, screen reader) and animation-free by default, no extra
 * dependency, used for the handoff customer panel's Order/Actions/
 * Notes/Past conversations sections (UI-111). Deliberately not a new
 * Radix primitive: the app has no accordion need anywhere else, and
 * `<details>` already does the whole job. */
export function Collapsible({
  title,
  defaultOpen = false,
  children,
}: {
  title: string
  defaultOpen?: boolean
  children: React.ReactNode
}) {
  return (
    <details className="group border-border border-b py-1 last:border-b-0" open={defaultOpen}>
      <summary className="[&::-webkit-details-marker]:hidden text-foreground flex cursor-pointer list-none items-center justify-between gap-2 py-2 text-sm font-medium">
        {title}
        <ChevronDownIcon className="text-muted-foreground size-4 shrink-0 transition-transform group-open:rotate-180" aria-hidden="true" />
      </summary>
      <div className="pb-3 text-sm">{children}</div>
    </details>
  )
}
