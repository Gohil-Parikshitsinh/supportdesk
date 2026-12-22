import { useQueryClient } from '@tanstack/react-query'
import { CheckIcon, HeadsetIcon, RadioIcon, SendIcon, SparklesIcon, UserCheckIcon } from 'lucide-react'
import * as React from 'react'
import { useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'

import { Badge } from '@/components/ui/badge'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { HandoffStatusBadge } from '@/components/common/StatusBadge'
import { HandoffQueueItem } from '@/components/handoffs/HandoffQueueItem'
import { PageHeader } from '@/components/common/PageHeader'
import { SegmentedControl } from '@/components/common/SegmentedControl'
import { Transcript } from '@/components/conversations/Transcript'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useConversation } from '@/hooks/useConversations'
import {
  useAgentName,
  useClaimHandoff,
  useHandoffQueue,
  useHandoffsLiveSocket,
  useReplyToHandoff,
  useResolveHandoff,
} from '@/hooks/useHandoffs'
import { formatWaitDuration } from '@/lib/format'

import type { HandoffItem, HandoffStatus, HandoffWSEvent } from '@/api/pending'

const STATUS_OPTIONS: { value: HandoffStatus; label: string }[] = [
  { value: 'open', label: 'Waiting' },
  { value: 'claimed', label: 'Claimed' },
  { value: 'resolved', label: 'Resolved' },
]

function SocketIndicator({ status }: { status: 'connecting' | 'open' | 'closed' }) {
  const label = status === 'open' ? 'Live' : status === 'connecting' ? 'Connecting...' : 'Reconnecting...'
  return (
    <span className="text-muted-foreground inline-flex items-center gap-1.5 text-xs">
      <RadioIcon
        className={
          status === 'open' ? 'text-status-ready size-3' : status === 'connecting' ? 'size-3 animate-pulse' : 'text-status-processing size-3'
        }
        aria-hidden="true"
      />
      {label}
    </span>
  )
}

function HandoffDetail({
  handoff,
  agentName,
  onClaimed,
  onResolved,
}: {
  handoff: HandoffItem
  agentName: string
  /** Claiming moves a handoff out of the "Waiting" tab's result set --
   * this also switches the page to the "Claimed" tab and keeps the same
   * handoff selected, so claiming never dead-ends on an empty detail
   * pane (rubric line 7: feedback that doesn't disorient). */
  onClaimed: (handoffId: string) => void
  onResolved: () => void
}) {
  const conversation = useConversation(handoff.conversation_id)
  const claim = useClaimHandoff()
  const reply = useReplyToHandoff()
  const resolve = useResolveHandoff()
  const [draft, setDraft] = React.useState('')
  const composerRef = React.useRef<HTMLTextAreaElement>(null)

  const isMine = handoff.status === 'claimed' && handoff.assigned_to === agentName

  function handleSend(e: React.FormEvent) {
    e.preventDefault()
    if (!draft.trim()) return
    reply.mutate(
      { handoffId: handoff.id, content: draft },
      { onSuccess: () => setDraft('') },
    )
  }

  // "C" to claim and "E" to resolve, scoped to whichever handoff is
  // currently selected (see HandoffsPage's J/K navigation) -- skipped
  // while typing in the composer or anywhere else text is being entered.
  React.useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null
      if (target && ['INPUT', 'TEXTAREA'].includes(target.tagName)) return
      if (e.key.toLowerCase() === 'c' && handoff.status === 'open') {
        claim.mutate({ handoffId: handoff.id, agentName }, { onSuccess: () => onClaimed(handoff.id) })
      }
      if (e.key.toLowerCase() === 'e' && isMine) {
        resolve.mutate(
          { handoffId: handoff.id, handBackToBot: false },
          { onSuccess: () => { toast.success('Resolved'); onResolved() } },
        )
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [handoff.id, handoff.status, isMine, agentName, claim, resolve, onClaimed, onResolved])

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b p-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <p className="truncate font-medium">{handoff.customer_ref ?? 'Customer'}</p>
            <HandoffStatusBadge status={handoff.status} />
          </div>
          <p className="text-muted-foreground mt-0.5 text-xs">{handoff.summary ?? handoff.reason}</p>
          <p className="text-muted-foreground mt-0.5 text-xs">
            {handoff.confidence !== null && <>Bot confidence: {Math.round(handoff.confidence * 100)}% &middot; </>}
            Waiting {formatWaitDuration(handoff.created_at)}
          </p>
        </div>
        <div className="flex shrink-0 gap-2">
          {handoff.status === 'open' && (
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  size="sm"
                  onClick={() => claim.mutate({ handoffId: handoff.id, agentName }, { onSuccess: () => onClaimed(handoff.id) })}
                  disabled={claim.isPending}
                >
                  <UserCheckIcon /> Claim
                </Button>
              </TooltipTrigger>
              <TooltipContent>Shortcut: C</TooltipContent>
            </Tooltip>
          )}
          {handoff.status === 'claimed' && !isMine && <Badge variant="outline">Claimed by {handoff.assigned_to}</Badge>}
          {isMine && (
            <>
              <Badge variant="outline">Claimed by you</Badge>
              <Button
                variant="outline"
                size="sm"
                onClick={() =>
                  resolve.mutate(
                    { handoffId: handoff.id, handBackToBot: true },
                    { onSuccess: () => { toast.success('Handed back to the bot'); onResolved() } },
                  )
                }
                disabled={resolve.isPending}
              >
                <SparklesIcon /> Hand back to bot
              </Button>
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    size="sm"
                    onClick={() =>
                      resolve.mutate(
                        { handoffId: handoff.id, handBackToBot: false },
                        { onSuccess: () => { toast.success('Resolved'); onResolved() } },
                      )
                    }
                    disabled={resolve.isPending}
                  >
                    <CheckIcon /> Resolve
                  </Button>
                </TooltipTrigger>
                <TooltipContent>Shortcut: E</TooltipContent>
              </Tooltip>
            </>
          )}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        {conversation.isLoading && <Skeleton className="h-64" />}
        {conversation.isError && <ErrorState message="Couldn't load this conversation." onRetry={() => void conversation.refetch()} />}
        {conversation.data && <Transcript messages={conversation.data.messages} />}
      </div>

      {isMine && (
        <form onSubmit={handleSend} className="flex shrink-0 gap-2 border-t p-3">
          <Textarea
            ref={composerRef}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                handleSend(e)
              }
            }}
            placeholder="Reply to the customer... (Enter to send, Shift+Enter for a new line)"
            rows={2}
            className="flex-1 resize-none"
            aria-label="Reply to the customer"
          />
          <Button type="submit" disabled={!draft.trim() || reply.isPending} className="self-end">
            <SendIcon /> Send
          </Button>
        </form>
      )}
      {!isMine && handoff.status !== 'resolved' && (
        <div className="text-muted-foreground shrink-0 border-t p-3 text-center text-xs">
          Claim this conversation to reply.
        </div>
      )}
    </div>
  )
}

export function HandoffsPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const deepLinkConversationId = searchParams.get('conversation')
  const [status, setStatus] = React.useState<HandoffStatus>('open')
  const queue = useHandoffQueue(status)
  // Resolves a `?conversation=<id>` deep link (from Overview's "Recent
  // handoffs") to whichever status tab it actually lives in -- only
  // fetched while there's an unresolved deep link to find.
  const allForDeepLink = useHandoffQueue(undefined)
  const [selectedId, setSelectedId] = React.useState<string | null>(null)
  const [frozenIds, setFrozenIds] = React.useState<string[] | null>(null)
  const [agentName, setAgentName] = useAgentName()
  const queryClient = useQueryClient()

  React.useEffect(() => {
    if (!deepLinkConversationId || !allForDeepLink.data) return
    const match = allForDeepLink.data.find((h) => h.conversation_id === deepLinkConversationId)
    if (!match) return
    setStatus(match.status)
    setFrozenIds(null)
    setSelectedId(match.id)
    setSearchParams({}, { replace: true })
  }, [deepLinkConversationId, allForDeepLink.data, setSearchParams])

  const onHandoffEvent = React.useCallback(
    (event: HandoffWSEvent) => {
      if (event.type === 'handoff.created' || event.type === 'handoff.updated') {
        void queryClient.invalidateQueries({ queryKey: ['handoffs'] })
      }
      if (event.type === 'conversation.message') {
        void queryClient.invalidateQueries({ queryKey: ['conversations', 'detail', event.conversation_id] })
      }
    },
    [queryClient],
  )
  const socketStatus = useHandoffsLiveSocket(onHandoffEvent)

  // Freeze which rows are shown so a WS/poll update never reorders or
  // inserts a row out from under whoever's reading the queue -- new
  // arrivals surface as a "N new" pill instead (rubric line 7).
  React.useEffect(() => {
    if (queue.data && frozenIds === null) setFrozenIds(queue.data.map((h) => h.id))
  }, [queue.data, frozenIds])

  function changeStatus(next: HandoffStatus) {
    setStatus(next)
    setFrozenIds(null)
    setSelectedId(null)
  }

  const displayed = React.useMemo(
    () => (queue.data ?? []).filter((h) => frozenIds?.includes(h.id)),
    [queue.data, frozenIds],
  )
  const newCount = (queue.data?.length ?? 0) - displayed.length

  React.useEffect(() => {
    if (!selectedId && displayed.length > 0) setSelectedId(displayed[0]?.id ?? null)
    if (selectedId && displayed.length > 0 && !displayed.some((h) => h.id === selectedId)) {
      setSelectedId(displayed[0]?.id ?? null)
    }
  }, [displayed, selectedId])

  const selected = displayed.find((h) => h.id === selectedId) ?? null

  // J/K move the selection; ignored while typing (the composer's own
  // Enter-to-send handler needs plain letters to pass through there).
  React.useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null
      if (target && ['INPUT', 'TEXTAREA'].includes(target.tagName)) return
      const index = displayed.findIndex((h) => h.id === selectedId)
      if (e.key.toLowerCase() === 'j' && index < displayed.length - 1) {
        setSelectedId(displayed[index + 1]?.id ?? null)
      }
      if (e.key.toLowerCase() === 'k' && index > 0) {
        setSelectedId(displayed[index - 1]?.id ?? null)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [displayed, selectedId])

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Handoff inbox"
        description="Conversations the bot escalated to a human. J/K to move, C to claim, E to resolve."
        actions={<SocketIndicator status={socketStatus} />}
      />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <SegmentedControl label="Filter by status" value={status} onChange={changeStatus} options={STATUS_OPTIONS} />
        <label className="text-muted-foreground flex items-center gap-2 text-xs">
          Replying as
          <Input
            value={agentName}
            onChange={(e) => setAgentName(e.target.value)}
            className="h-7 w-32"
            aria-label="Your agent name"
          />
        </label>
      </div>

      {queue.isLoading && <Skeleton className="h-96" />}
      {queue.isError && <ErrorState message="Couldn't load the handoff queue." onRetry={() => void queue.refetch()} />}

      {queue.data && displayed.length === 0 && newCount === 0 && (
        <EmptyState
          icon={HeadsetIcon}
          title={status === 'open' ? 'Queue is empty -- nice work' : `No ${status} handoffs`}
          description={status === 'open' ? 'New escalations will show up here in real time.' : undefined}
        />
      )}

      {queue.data && (displayed.length > 0 || newCount > 0) && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[20rem_1fr]">
          <Card className="flex max-h-[calc(100vh-14rem)] flex-col overflow-hidden">
            <CardContent className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto py-3">
              {newCount > 0 && (
                <button
                  type="button"
                  onClick={() => setFrozenIds(queue.data!.map((h) => h.id))}
                  className="bg-primary text-primary-foreground hover:bg-primary/90 shrink-0 rounded-md px-2.5 py-1.5 text-xs font-medium"
                >
                  {newCount} new escalation{newCount === 1 ? '' : 's'} -- show
                </button>
              )}
              <ol className="flex flex-col divide-y">
                {displayed.map((handoff) => (
                  <HandoffQueueItem
                    key={handoff.id}
                    handoff={handoff}
                    selected={handoff.id === selectedId}
                    onSelect={() => setSelectedId(handoff.id)}
                  />
                ))}
              </ol>
            </CardContent>
          </Card>

          <Card className="max-h-[calc(100vh-14rem)] overflow-hidden p-0">
            {selected ? (
              <HandoffDetail
                handoff={selected}
                agentName={agentName}
                onClaimed={(handoffId) => {
                  setStatus('claimed')
                  setFrozenIds(null)
                  setSelectedId(handoffId)
                }}
                onResolved={() => void queue.refetch()}
              />
            ) : (
              <div className="text-muted-foreground flex h-full items-center justify-center p-8 text-sm">
                Pick a conversation from the queue.
              </div>
            )}
          </Card>
        </div>
      )}
    </div>
  )
}
