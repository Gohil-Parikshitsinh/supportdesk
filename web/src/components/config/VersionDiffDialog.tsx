import { diffLines } from 'diff'

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

interface VersionDiffDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  fromLabel: string
  toLabel: string
  fromText: string
  toText: string
  onConfirm?: () => void
  confirmLabel?: string
}

export function VersionDiffDialog({
  open,
  onOpenChange,
  fromLabel,
  toLabel,
  fromText,
  toText,
  onConfirm,
  confirmLabel = 'Activate',
}: VersionDiffDialogProps) {
  const parts = diffLines(fromText, toText)

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>
            Diff: {fromLabel} &rarr; {toLabel}
          </DialogTitle>
          <DialogDescription>
            Review the change before it takes effect -- this changes live agent behaviour.
          </DialogDescription>
        </DialogHeader>
        <pre className="bg-muted/40 max-h-96 overflow-auto rounded-md border p-3 font-mono text-xs leading-relaxed">
          {parts.map((part, i) => (
            <div
              key={i}
              className={cn(
                part.added && 'bg-status-ready/15 text-status-ready',
                part.removed && 'bg-status-failed/15 text-status-failed',
              )}
            >
              {part.value
                .split('\n')
                .filter((_, idx, arr) => idx < arr.length - 1 || part.value.endsWith('\n') === false)
                .map((line, lineIdx) => (
                  <div key={lineIdx}>
                    {part.added ? '+ ' : part.removed ? '- ' : '  '}
                    {line}
                  </div>
                ))}
            </div>
          ))}
        </pre>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Close
          </Button>
          {onConfirm && (
            <Button
              onClick={() => {
                onConfirm()
                onOpenChange(false)
              }}
            >
              {confirmLabel}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
