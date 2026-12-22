import { SendIcon, Trash2Icon, WebhookIcon } from 'lucide-react'
import * as React from 'react'
import { toast } from 'sonner'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { PageHeader } from '@/components/common/PageHeader'
import { formatRelativeTime } from '@/lib/format'
import { CreateWebhookDialog } from '@/components/webhooks/CreateWebhookDialog'
import { SecretOnceDialog } from '@/components/webhooks/SecretOnceDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import {
  useCreateWebhook,
  useDeleteWebhook,
  useSendTestWebhook,
  useUpdateWebhook,
  useWebhookDeliveries,
  useWebhooks,
} from '@/hooks/useWebhooks'

const DELIVERY_STYLE: Record<string, string> = {
  succeeded: 'text-status-ready',
  failed: 'text-status-failed',
  pending: 'text-status-processing',
}

function DeliveriesLog({ webhookId }: { webhookId: string }) {
  const deliveries = useWebhookDeliveries(webhookId)

  if (deliveries.isLoading) return <Skeleton className="h-16" />
  if (deliveries.isError) return <ErrorState message="Couldn't load deliveries." />
  if (!deliveries.data || deliveries.data.length === 0) {
    return <p className="text-muted-foreground text-xs">No deliveries yet.</p>
  }

  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Event</TableHead>
          <TableHead>Status</TableHead>
          <TableHead>Attempts</TableHead>
          <TableHead>Last error</TableHead>
          <TableHead>When</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {deliveries.data.map((delivery) => (
          <TableRow key={delivery.id}>
            <TableCell className="font-mono text-xs">{delivery.event}</TableCell>
            <TableCell className={DELIVERY_STYLE[delivery.status]}>{delivery.status}</TableCell>
            <TableCell>{delivery.attempts}</TableCell>
            <TableCell className="max-w-56 truncate text-xs" title={delivery.last_error ?? undefined}>
              {delivery.last_error ?? '--'}
            </TableCell>
            <TableCell className="text-xs" title={new Date(delivery.created_at).toLocaleString()}>{formatRelativeTime(delivery.created_at)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

export function WebhooksPage() {
  const webhooks = useWebhooks()
  const createWebhook = useCreateWebhook()
  const updateWebhook = useUpdateWebhook()
  const deleteWebhook = useDeleteWebhook()
  const sendTest = useSendTestWebhook()

  const [newSecret, setNewSecret] = React.useState<string | null>(null)
  const [pendingDelete, setPendingDelete] = React.useState<string | null>(null)

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Webhooks"
        description="Deliver conversation and action events to your own systems."
        actions={
          <CreateWebhookDialog
            submitting={createWebhook.isPending}
            onCreate={(url, events) =>
              createWebhook.mutate(
                { url, events },
                {
                  onSuccess: (webhook) => setNewSecret(webhook.signing_secret),
                  onError: () => toast.error('Failed to create webhook'),
                },
              )
            }
          />
        }
      />

      <Card>
        <CardHeader>
          <CardTitle>Endpoints</CardTitle>
        </CardHeader>
        <CardContent>
          {webhooks.isLoading && <Skeleton className="h-32" />}
          {webhooks.isError && <ErrorState message="Couldn't load webhooks." onRetry={() => void webhooks.refetch()} />}
          {webhooks.data && webhooks.data.length === 0 && (
            <EmptyState icon={WebhookIcon} title="No webhooks configured" description="Add one to start receiving events." />
          )}
          {webhooks.data && webhooks.data.length > 0 && (
            <ol className="flex flex-col divide-y">
              {webhooks.data.map((webhook) => (
                <li key={webhook.id} className="flex flex-col gap-3 py-4">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="font-mono text-sm">{webhook.url}</p>
                      <div className="mt-1 flex flex-wrap gap-1">
                        {webhook.events.map((event) => (
                          <Badge key={event} variant="outline" className="font-mono text-[10px]">
                            {event}
                          </Badge>
                        ))}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <Switch
                        checked={webhook.enabled}
                        aria-label={`${webhook.enabled ? 'Disable' : 'Enable'} webhook`}
                        onCheckedChange={(checked) => updateWebhook.mutate({ id: webhook.id, patch: { enabled: checked } })}
                      />
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={sendTest.isPending}
                        onClick={() =>
                          sendTest.mutate(webhook.id, {
                            onSuccess: (delivery) =>
                              toast[delivery.status === 'succeeded' ? 'success' : 'error'](
                                `Test delivery ${delivery.status}`,
                              ),
                          })
                        }
                      >
                        <SendIcon /> Send test
                      </Button>
                      <Button variant="ghost" size="icon" aria-label="Delete webhook" onClick={() => setPendingDelete(webhook.id)}>
                        <Trash2Icon className="text-destructive" />
                      </Button>
                    </div>
                  </div>
                  <DeliveriesLog webhookId={webhook.id} />
                </li>
              ))}
            </ol>
          )}
        </CardContent>
      </Card>

      <SecretOnceDialog secret={newSecret} onClose={() => setNewSecret(null)} />

      <ConfirmDialog
        open={pendingDelete !== null}
        onOpenChange={(open) => !open && setPendingDelete(null)}
        title="Delete webhook?"
        description="Events will stop being delivered to this endpoint."
        destructive
        confirmLabel="Delete"
        onConfirm={async () => {
          if (!pendingDelete) return
          await deleteWebhook.mutateAsync(pendingDelete)
          toast.success('Webhook deleted')
        }}
      />
    </div>
  )
}
