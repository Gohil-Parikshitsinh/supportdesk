import * as React from 'react'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

export function CreateApiKeyDialog({
  onCreate,
  submitting,
}: {
  onCreate: (name: string, admin: boolean) => void
  submitting: boolean
}) {
  const [open, setOpen] = React.useState(false)
  const [name, setName] = React.useState('')
  const [type, setType] = React.useState<'admin' | 'widget'>('admin')

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (!next) setName('')
      }}
    >
      <DialogTrigger asChild>
        <Button>Create key</Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Create API key</DialogTitle>
          <DialogDescription>Shown once -- copy it before closing this dialog.</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <div className="space-y-2">
            <Label htmlFor="key-name">Name</Label>
            <Input id="key-name" placeholder="e.g. Backend server" value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="key-type">Type</Label>
            <Select value={type} onValueChange={(v) => setType(v as 'admin' | 'widget')}>
              <SelectTrigger id="key-type" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="admin">Admin (sd_live_...)</SelectItem>
                <SelectItem value="widget">Widget (sd_pub_...)</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button
            disabled={!name || submitting}
            onClick={() => {
              onCreate(name, type === 'admin')
              setOpen(false)
            }}
          >
            {submitting ? 'Creating...' : 'Create'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
