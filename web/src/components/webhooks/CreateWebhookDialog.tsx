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

import type { WebhookEvent } from '@/api/pending'

const EVENT_OPTIONS: WebhookEvent[] = ['conversation.escalated', 'action.executed', 'conversation.closed']

export function CreateWebhookDialog({
  onCreate,
  submitting,
}: {
  onCreate: (url: string, events: WebhookEvent[]) => void
  submitting: boolean
}) {
  const [open, setOpen] = React.useState(false)
  const [url, setUrl] = React.useState('')
  const [events, setEvents] = React.useState<WebhookEvent[]>(['conversation.escalated'])

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (!next) {
          setUrl('')
          setEvents(['conversation.escalated'])
        }
      }}
    >
      <DialogTrigger asChild>
        <Button>Add webhook</Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add webhook endpoint</DialogTitle>
          <DialogDescription>We'll sign every delivery; the secret is shown once after creation.</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <div className="space-y-2">
            <Label htmlFor="webhook-url">Endpoint URL</Label>
            <Input id="webhook-url" placeholder="https://example.com/hooks/supportdesk" value={url} onChange={(e) => setUrl(e.target.value)} />
          </div>
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">Events</legend>
            {EVENT_OPTIONS.map((event) => (
              <label key={event} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={events.includes(event)}
                  onChange={(e) =>
                    setEvents((prev) => (e.target.checked ? [...prev, event] : prev.filter((ev) => ev !== event)))
                  }
                  className="accent-primary size-3.5"
                />
                <span className="font-mono">{event}</span>
              </label>
            ))}
          </fieldset>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button
            disabled={!url || events.length === 0 || submitting}
            onClick={() => {
              onCreate(url, events)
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
