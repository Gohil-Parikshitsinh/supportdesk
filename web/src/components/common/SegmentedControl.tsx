import { cn } from '@/lib/utils'

/**
 * A plain button group styled like `ui/tabs.tsx`, used for *filtering* a
 * list shown elsewhere on the page (e.g. conversations by status) --
 * deliberately not Radix `Tabs`: Tabs' ARIA contract requires each
 * trigger's `aria-controls` to point at a `tabpanel` it shows/hides,
 * which doesn't hold here (the filtered list lives in a separate Card,
 * not a tabpanel), and axe correctly flags that as invalid ARIA.
 * `role="group"` + `aria-pressed` describes a filter control accurately.
 */
export function SegmentedControl<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: { value: T; label: string }[]
  onChange: (value: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="bg-muted text-muted-foreground inline-flex h-9 w-fit items-center justify-center rounded-lg p-1">
      {options.map((option) => {
        const active = option.value === value
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(option.value)}
            className={cn(
              'inline-flex h-7 items-center justify-center rounded-md px-3 py-1 text-sm font-medium whitespace-nowrap transition-[color,box-shadow]',
              active ? 'bg-background text-foreground shadow-sm' : 'hover:text-foreground',
            )}
          >
            {option.label}
          </button>
        )
      })}
    </div>
  )
}
