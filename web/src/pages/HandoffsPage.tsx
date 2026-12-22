import { HeadsetIcon, SendIcon } from 'lucide-react'
import * as React from 'react'
import { toast } from 'sonner'

import { Badge } from '@/components/ui/badge'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { PageHeader } from '@/components/common/PageHeader'
import { Transcript } from '@/components/conversations/Transcript'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { useConversation } from '@/hooks/useConversations'
import { useClaimHandoff, useHandoffQueue, useReplyToHandoff, useResolveHandoff } from '@/hooks/useHandoffs'

function HandoffDetail({ conversationId }: { conversationId: string }) {
  const conversation = useConversation(conversationId)
  const claim = useClaimHandoff()
  const reply = useReplyToHandoff()
  const resolve = useResolveHandoff()
  const [draft, setDraft] = React.useState('')

  if (conversation.isLoading) return <Skeleton className="h-96" />
  if (conversation.isError || !conversation.data) return <ErrorState message="Couldn't load this conversation." />

  const handoff = conversation.data.conversation.handoff
  if (!handoff) return <p className="text-muted-foreground text-sm">This conversation was already resolved.</p>

  function handleSend(e: React.FormEvent) {
    e.preventDefault()
    if (!draft.trim() || !handoff) return
    reply.mutate(
      { handoffId: handoff.id, content: draft, conversationId },
      { onSuccess: () => setDraft('') },
    )
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border p-3">
        <div>
          <p className="text-sm font-medium">{conversation.data.conversation.customer_label}</p>
          <p className="text-muted-foreground text-xs">{handoff.reason}</p>
          <p className="text-muted-foreground text-xs">Bot confidence: {Math.round(handoff.confidence * 100)}%</p>
        </div>
        <div className="flex gap-2">
          {!handoff.claimed_by ? (
            <Button size="sm" onClick={() => claim.mutate(handoff.id)}>
              Claim
            </Button>
          ) : (
            <Badge variant="outline">Claimed by {handoff.claimed_by}</Badge>
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={() => resolve.mutate({ handoffId: handoff.id, handBackToBot: true }, { onSuccess: () => toast.success('Handed back to bot') })}
          >
            Hand back to bot
          </Button>
          <Button
            size="sm"
            onClick={() => resolve.mutate({ handoffId: handoff.id, handBackToBot: false }, { onSuccess: () => toast.success('Resolved') })}
          >
            Resolve
          </Button>
        </div>
      </div>

      <Transcript messages={conversation.data.messages} />

      <form onSubmit={handleSend} className="flex gap-2">
        <Textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Reply to the customer..."
          rows={2}
          className="flex-1"
          aria-label="Reply"
        />
        <Button type="submit" disabled={!draft.trim() || reply.isPending}>
          <SendIcon /> Send
        </Button>
      </form>
    </div>
  )
}

export function HandoffsPage() {
  const queue = useHandoffQueue()
  const [selectedId, setSelectedId] = React.useState<string | null>(null)

  React.useEffect(() => {
    if (!selectedId && queue.data && queue.data.length > 0) {
      setSelectedId(queue.data[0]?.id ?? null)
    }
  }, [queue.data, selectedId])

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Handoff inbox" description="Conversations the bot escalated to a human." />

      {queue.isLoading && <Skeleton className="h-96" />}
      {queue.isError && <ErrorState message="Couldn't load the handoff queue." onRetry={() => void queue.refetch()} />}

      {queue.data && queue.data.length === 0 && (
        <EmptyState icon={HeadsetIcon} title="Queue is empty -- nice work" description="New escalations will show up here." />
      )}

      {queue.data && queue.data.length > 0 && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[18rem_1fr]">
          <Card>
            <CardContent className="py-3">
              <ol className="flex flex-col divide-y">
                {queue.data.map((conversation) => (
                  <li key={conversation.id}>
                    <button
                      type="button"
                      onClick={() => setSelectedId(conversation.id)}
                      className={`w-full rounded-md px-2 py-2 text-left text-sm ${
                        selectedId === conversation.id ? 'bg-accent text-accent-foreground' : 'hover:bg-accent/40'
                      }`}
                    >
                      <p className="font-medium">{conversation.customer_label}</p>
                      <p className="text-muted-foreground truncate text-xs">{conversation.last_message_preview}</p>
                    </button>
                  </li>
                ))}
              </ol>
            </CardContent>
          </Card>

          <Card>
            <CardContent className="py-6">{selectedId && <HandoffDetail conversationId={selectedId} />}</CardContent>
          </Card>
        </div>
      )}
    </div>
  )
}
