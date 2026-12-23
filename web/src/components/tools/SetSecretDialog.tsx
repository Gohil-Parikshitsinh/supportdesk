import * as React from 'react'

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

export function SetSecretDialog({
  open,
  onOpenChange,
  toolName,
  onSubmit,
  submitting,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  toolName: string
  onSubmit: (value: string) => void
  submitting: boolean
}) {
  const [value, setValue] = React.useState('')

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        onOpenChange(next)
        if (!next) setValue('')
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="font-mono">{toolName}</DialogTitle>
          <DialogDescription>
            Set this tool's secret (e.g. an API key it needs). It's masked immediately and never shown
            again -- to change it, set a new one.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2">
          <Label htmlFor="tool-secret">Secret value</Label>
          <Input id="tool-secret" type="password" value={value} onChange={(e) => setValue(e.target.value)} autoComplete="off" />
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button disabled={!value || submitting} onClick={() => onSubmit(value)}>
            {submitting ? 'Saving...' : 'Save secret'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
