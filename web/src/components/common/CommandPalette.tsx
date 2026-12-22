import { SearchIcon } from 'lucide-react'
import * as React from 'react'
import { useNavigate } from 'react-router-dom'

import { NAV_ITEMS } from '@/components/app-shell/Sidebar'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'

/** Window event Topbar's visible trigger button dispatches to open the
 * palette, so it doesn't need the open state lifted into a shared
 * context just for one button. */
const OPEN_EVENT = 'supportdesk:open-command-palette'
export function openCommandPalette() {
  window.dispatchEvent(new Event(OPEN_EVENT))
}

/** Global Cmd/Ctrl+K palette -- jump to any screen without the mouse.
 * Mounted once in `AppShell`. A thin wrapper over the existing Dialog +
 * Input primitives (no new dependency, per the "no second UI kit"
 * guardrail), not the `cmdk` package. */
export function CommandPalette() {
  const [open, setOpen] = React.useState(false)
  const [query, setQuery] = React.useState('')
  const [activeIndex, setActiveIndex] = React.useState(0)
  const navigate = useNavigate()

  const results = React.useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return NAV_ITEMS
    return NAV_ITEMS.filter((item) => item.label.toLowerCase().includes(q))
  }, [query])

  React.useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setOpen((v) => !v)
      }
    }
    function onOpenRequest() {
      setOpen(true)
    }
    window.addEventListener('keydown', onKeyDown)
    window.addEventListener(OPEN_EVENT, onOpenRequest)
    return () => {
      window.removeEventListener('keydown', onKeyDown)
      window.removeEventListener(OPEN_EVENT, onOpenRequest)
    }
  }, [])

  React.useEffect(() => {
    if (open) {
      setQuery('')
      setActiveIndex(0)
    }
  }, [open])

  React.useEffect(() => {
    setActiveIndex(0)
  }, [query])

  function go(index: number) {
    const item = results[index]
    if (!item) return
    navigate(item.to)
    setOpen(false)
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="top-[20%] max-w-md translate-y-0 gap-0 p-0" showClose={false}>
        <DialogTitle className="sr-only">Jump to a screen</DialogTitle>
        <div className="flex items-center gap-2 border-b px-3">
          <SearchIcon className="text-muted-foreground size-4 shrink-0" aria-hidden="true" />
          <Input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to..."
            aria-label="Jump to a screen"
            className="border-none shadow-none focus-visible:ring-0"
            onKeyDown={(e) => {
              if (e.key === 'ArrowDown') {
                e.preventDefault()
                setActiveIndex((i) => Math.min(i + 1, results.length - 1))
              } else if (e.key === 'ArrowUp') {
                e.preventDefault()
                setActiveIndex((i) => Math.max(i - 1, 0))
              } else if (e.key === 'Enter') {
                e.preventDefault()
                go(activeIndex)
              }
            }}
          />
          <kbd className="text-muted-foreground bg-muted shrink-0 rounded border px-1.5 py-0.5 text-[10px]">Esc</kbd>
        </div>
        <ul role="listbox" aria-label="Screens" className="max-h-80 overflow-y-auto p-1.5">
          {results.length === 0 && <li className="text-muted-foreground px-3 py-6 text-center text-sm">No matches</li>}
          {results.map((item, i) => (
            <li key={item.to}>
              <button
                type="button"
                role="option"
                aria-selected={i === activeIndex}
                onMouseEnter={() => setActiveIndex(i)}
                onClick={() => go(i)}
                className={cn(
                  'flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-sm',
                  i === activeIndex ? 'bg-accent text-accent-foreground' : 'hover:bg-accent/60',
                )}
              >
                <item.icon className="size-4 shrink-0" aria-hidden="true" />
                {item.label}
              </button>
            </li>
          ))}
        </ul>
      </DialogContent>
    </Dialog>
  )
}
