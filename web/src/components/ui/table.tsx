import * as React from 'react'

import { cn } from '@/lib/utils'

/** Wave 3 (W3B-003): visible horizontal-scroll affordance (always-on
 * thin scrollbar + edge fade, see `.table-scroll`/`.table-scroll-wrap`
 * in index.css) for every table in the app, not just Tools/Webhooks --
 * the wave-2 UI review's own non-blocking nit was that these scrolled
 * at 375px with no visible sign there was more to see. `data-at-start`/
 * `data-at-end` are kept in sync with real scroll position (and
 * container resize) so the fade only shows on the side there's still
 * content to reveal. */
function Table({ className, ...props }: React.ComponentProps<'table'>) {
  const scrollRef = React.useRef<HTMLDivElement>(null)
  const [atStart, setAtStart] = React.useState(true)
  const [atEnd, setAtEnd] = React.useState(true)

  const update = React.useCallback(() => {
    const el = scrollRef.current
    if (!el) return
    setAtStart(el.scrollLeft <= 1)
    setAtEnd(el.scrollLeft + el.clientWidth >= el.scrollWidth - 1)
  }, [])

  React.useEffect(() => {
    update()
    const el = scrollRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(update)
    observer.observe(el)
    return () => observer.disconnect()
  }, [update])

  return (
    <div className="table-scroll-wrap w-full" data-at-start={atStart} data-at-end={atEnd}>
      <div ref={scrollRef} onScroll={update} className="table-scroll w-full overflow-x-auto">
        <table data-slot="table" className={cn('w-full caption-bottom text-sm', className)} {...props} />
      </div>
    </div>
  )
}

function TableHeader({ className, ...props }: React.ComponentProps<'thead'>) {
  return <thead data-slot="table-header" className={cn('[&_tr]:border-b', className)} {...props} />
}

function TableBody({ className, ...props }: React.ComponentProps<'tbody'>) {
  return <tbody data-slot="table-body" className={cn('[&_tr:last-child]:border-0', className)} {...props} />
}

function TableRow({ className, ...props }: React.ComponentProps<'tr'>) {
  return (
    <tr
      data-slot="table-row"
      className={cn('hover:bg-muted/50 border-b transition-colors', className)}
      {...props}
    />
  )
}

function TableHead({ className, ...props }: React.ComponentProps<'th'>) {
  return (
    <th
      data-slot="table-head"
      className={cn(
        'text-muted-foreground h-10 px-3 text-left align-middle font-medium whitespace-nowrap',
        className,
      )}
      {...props}
    />
  )
}

function TableCell({ className, ...props }: React.ComponentProps<'td'>) {
  return <td data-slot="table-cell" className={cn('p-3 align-middle whitespace-nowrap', className)} {...props} />
}

export { Table, TableBody, TableCell, TableHead, TableHeader, TableRow }
