import { useQueryClient } from '@tanstack/react-query'
import { AlertTriangleIcon, CheckIcon, HeadsetIcon, RadioIcon, SendIcon, SearchIcon, UserCheckIcon } from 'lucide-react'
import * as React from 'react'
import { useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'

import { CustomerPanel } from '@/components/handoffs/CustomerPanel'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { HandoffStatusBadge } from '@/components/common/StatusBadge'
import { HandoffQueueItem } from '@/components/handoffs/HandoffQueueItem'
import { PageHeader } from '@/components/common/PageHeader'
import { SegmentedControl } from '@/components/common/SegmentedControl'
import { ActionCallCard } from '@/components/chat/ActionCallCard'
import { StepTimeline } from '@/components/chat/StepTimeline'
import { Transcript } from '@/components/conversations/Transcript'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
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

/** The "why it was handed off" card -- warning tokens per the green
 * theme's token spec, shown at the top of the conversation column so
 * the escalation reason is the first thing an agent reads, independent
 * of which tab (Conversation/Agent steps/Actions) they're on. */
function HandoffSummaryCard({ handoff }: { handoff: HandoffItem }) {
  return (
    <div className="bg-warning-card border-warning-border flex items-start gap-2 rounded-lg border p-3 text-sm">
      <AlertTriangleIcon className="text-warning mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <div className="min-w-0">
        <p className="text-warning font-medium">Why it was handed off</p>
        {/* Full-opacity `text-warning` throughout -- an opacity modifier
            here (e.g. `text-warning/80`) blends towards the card
            background and silently drops below the 4.5:1 text contrast
            this token was verified at (caught by axe on this exact
            line during this wave's own review). */}
        <p className="text-warning mt-0.5">{handoff.summary ?? handoff.reason}</p>
        {handoff.confidence !== null && (
          <p className="text-warning mt-0.5 text-xs">Bot confidence: {Math.round(handoff.confidence * 100)}%</p>
        )}
      </div>
    </div>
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
  const [handBack, setHandBack] = React.useState(false)
  const composerRef = React.useRef<HTMLTextAreaElement>(null)
  const transcriptScrollRef = React.useRef<HTMLDivElement>(null)

  const isMine = handoff.status === 'claimed' && handoff.assigned_to === agentName
  const messageCount = conversation.data?.messages.length ?? 0

  // Wave 3 fix round 1: an independent reviewer found a sent reply
  // doesn't scroll the transcript into view (scrollTop stayed 0 while
  // the content grew past the visible area) -- a real regression from
  // this wave's inbox rebuild (the old two-column layout's single
  // scroll container happened to already be scrolled near the bottom;
  // the new tabbed layout's own scroll container never got an
  // auto-scroll-to-bottom at all). Scrolls to the bottom whenever the
  // message count changes, same approach the widget already uses for
  // its own message list.
  React.useEffect(() => {
    const el = transcriptScrollRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messageCount])

  // Radix `Tabs` unmounts an inactive tab's content by default, so if a
  // reply arrives while "Agent steps"/"Actions" is the active tab, the
  // effect above runs against a `null` ref (nothing to scroll -- the
  // transcript isn't visible anyway) and never re-fires once the
  // element remounts later. This callback ref scrolls to the bottom the
  // instant the Conversation tab's content (re)mounts, whatever the
  // reason, so switching back to it always lands on the latest message.
  const setTranscriptScrollEl = React.useCallback((el: HTMLDivElement | null) => {
    transcriptScrollRef.current = el
    if (el) el.scrollTop = el.scrollHeight
  }, [])

  function handleSend(e: React.FormEvent) {
    e.preventDefault()
    if (!draft.trim()) return
    reply.mutate(
      { handoffId: handoff.id, content: draft },
      {
        onSuccess: () => {
          setDraft('')
          // Wave 3 (W3B-009): the composer's "hand back to agent"
          // checkbox replaces the old standalone "Hand back to bot"
          // button -- same `resolve(handBackToBot: true)` call, just
          // triggered from the reply flow instead of a separate control
          // (token spec: "a composer with a 'hand back to agent'
          // checkbox and a 'Send reply' button").
          if (handBack) {
            resolve.mutate(
              { handoffId: handoff.id, handBackToBot: true },
              { onSuccess: () => { toast.success('Replied and handed back to the bot'); onResolved() } },
            )
          }
        },
      },
    )
  }

  // Shared by the "C"/"E" keyboard shortcuts below and the mobile/tablet
  // Claim/Resolve buttons in the header (item 17, Wave 4 Codex finding
  // PR #7): those actions previously existed only in `CustomerPanel`,
  // whose column is `hidden ... lg:block` -- below the `lg` breakpoint a
  // touch/mobile user had no way to claim or resolve a handoff at all.
  function doClaim() {
    claim.mutate({ handoffId: handoff.id, agentName }, { onSuccess: () => onClaimed(handoff.id) })
  }
  function doResolve() {
    resolve.mutate(
      { handoffId: handoff.id, handBackToBot: false },
      { onSuccess: () => { toast.success('Resolved'); onResolved() } },
    )
  }

  // "C" to claim and "E" to resolve, scoped to whichever handoff is
  // currently selected (see HandoffsPage's J/K navigation) -- skipped
  // while typing in the composer or anywhere else text is being entered.
  React.useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null
      if (target && ['INPUT', 'TEXTAREA'].includes(target.tagName)) return
      if (e.key.toLowerCase() === 'c' && handoff.status === 'open') doClaim()
      if (e.key.toLowerCase() === 'e' && isMine) doResolve()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [handoff.id, handoff.status, isMine, agentName, claim, resolve, onClaimed, onResolved])

  const messages = conversation.data?.messages ?? []
  const allSteps = messages.flatMap((m) => m.steps)
  const allActions = conversation.data?.actions ?? []

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b p-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <p className="truncate font-medium">{handoff.customer_ref ?? 'Customer'}</p>
            <HandoffStatusBadge status={handoff.status} />
          </div>
          <p className="text-muted-foreground mt-0.5 text-xs">Waiting {formatWaitDuration(handoff.created_at)}</p>
        </div>
        {/* Below `lg`, `CustomerPanel`'s column (which normally holds
            these) is `hidden` -- these mirror its Claim/Resolve buttons
            so a touch/mobile user can still act on a handoff. Hidden at
            `lg:` to avoid showing both at once. */}
        <div className="flex shrink-0 gap-2 lg:hidden">
          {handoff.status === 'open' && (
            <Button size="sm" onClick={doClaim} disabled={claim.isPending}>
              <UserCheckIcon /> Claim
            </Button>
          )}
          {isMine && (
            <Button size="sm" onClick={doResolve} disabled={resolve.isPending}>
              <CheckIcon /> Resolve
            </Button>
          )}
        </div>
      </div>

      <div className="p-4 pb-0">
        <HandoffSummaryCard handoff={handoff} />
      </div>

      {conversation.isLoading && (
        <div className="p-4">
          <Skeleton className="h-64" />
        </div>
      )}
      {conversation.isError && (
        <div className="p-4">
          <ErrorState message="Couldn't load this conversation." onRetry={() => void conversation.refetch()} />
        </div>
      )}

      {conversation.data && (
        <Tabs defaultValue="conversation" className="flex min-h-0 flex-1 flex-col">
          <div className="px-4 pt-3">
            <TabsList>
              <TabsTrigger value="conversation">Conversation</TabsTrigger>
              <TabsTrigger value="steps">Agent steps</TabsTrigger>
              <TabsTrigger value="actions">Actions</TabsTrigger>
            </TabsList>
          </div>
          <TabsContent value="conversation" className="min-h-0 flex-1 overflow-hidden">
            <div
              ref={setTranscriptScrollEl}
              className="h-full overflow-y-auto p-4"
              tabIndex={0}
              aria-label="Conversation transcript"
            >
              <Transcript messages={messages} />
            </div>
          </TabsContent>
          <TabsContent value="steps" className="min-h-0 flex-1 overflow-y-auto p-4">
            {allSteps.length > 0 ? (
              <StepTimeline steps={allSteps} />
            ) : (
              <p className="text-muted-foreground text-sm">No agent steps recorded for this conversation.</p>
            )}
          </TabsContent>
          <TabsContent value="actions" className="min-h-0 flex-1 overflow-y-auto p-4">
            {allActions.length > 0 ? (
              <div className="flex flex-col gap-2">
                {allActions.map((action) => (
                  <ActionCallCard key={action.id} action={action} />
                ))}
              </div>
            ) : (
              <p className="text-muted-foreground text-sm">No actions taken in this conversation.</p>
            )}
          </TabsContent>
        </Tabs>
      )}

      {isMine && (
        <form onSubmit={handleSend} className="flex shrink-0 flex-col gap-2 border-t p-3">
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
            className="resize-none"
            aria-label="Reply to the customer"
          />
          <div className="flex items-center justify-between gap-2">
            <label className="text-muted-foreground flex items-center gap-2 text-xs">
              <input
                type="checkbox"
                checked={handBack}
                onChange={(e) => setHandBack(e.target.checked)}
                className="accent-primary size-3.5"
              />
              Hand back to agent after sending
            </label>
            <Button type="submit" variant="secondary" disabled={!draft.trim() || reply.isPending}>
              <SendIcon /> Send reply
            </Button>
          </div>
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
  const [search, setSearch] = React.useState('')
  const [reasonFilter, setReasonFilter] = React.useState('all')
  const [assigneeFilter, setAssigneeFilter] = React.useState('all')
  const queryClient = useQueryClient()
  const claim = useClaimHandoff()
  const resolve = useResolveHandoff()
  // Set right before `fetchNextPage()` (see `handleLoadMore` below) so
  // the freeze effect can tell "the queue grew because the user asked
  // for another page" apart from "the queue grew because a live WS/poll
  // update arrived" -- only the latter should count towards the "N new
  // escalations -- show" pill (item 20, Wave 4 Codex finding PR #3).
  const loadingMoreRef = React.useRef(false)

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
    if (!queue.data) return
    if (frozenIds === null || loadingMoreRef.current) {
      setFrozenIds(queue.data.map((h) => h.id))
      loadingMoreRef.current = false
    }
  }, [queue.data, frozenIds])

  function changeStatus(next: HandoffStatus) {
    setStatus(next)
    setFrozenIds(null)
    setSelectedId(null)
  }

  function handleLoadMore() {
    loadingMoreRef.current = true
    void queue.fetchNextPage()
  }

  const frozen = React.useMemo(
    () => (queue.data ?? []).filter((h) => frozenIds?.includes(h.id)),
    [queue.data, frozenIds],
  )
  const newCount = (queue.data?.length ?? 0) - frozen.length

  const reasons = React.useMemo(() => Array.from(new Set(frozen.map((h) => h.reason))), [frozen])
  const assignees = React.useMemo(
    () => Array.from(new Set(frozen.map((h) => h.assigned_to).filter((a): a is string => Boolean(a)))),
    [frozen],
  )

  const displayed = React.useMemo(() => {
    const term = search.trim().toLowerCase()
    return frozen.filter((h) => {
      if (reasonFilter !== 'all' && h.reason !== reasonFilter) return false
      if (assigneeFilter !== 'all' && h.assigned_to !== assigneeFilter) return false
      if (term) {
        const haystack = `${h.customer_ref ?? ''} ${h.reason} ${h.summary ?? ''}`.toLowerCase()
        if (!haystack.includes(term)) return false
      }
      return true
    })
  }, [frozen, search, reasonFilter, assigneeFilter])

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

  const conversationForPanel = useConversation(selected?.conversation_id)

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

      {queue.data && displayed.length === 0 && newCount === 0 && frozen.length === 0 && (
        <EmptyState
          icon={HeadsetIcon}
          title={status === 'open' ? 'Queue is empty -- nice work' : `No ${status} handoffs`}
          description={status === 'open' ? 'New escalations will show up here in real time.' : undefined}
        />
      )}

      {queue.data && (frozen.length > 0 || newCount > 0) && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[18rem_1fr_19rem]">
          <Card className="flex max-h-[calc(100vh-14rem)] flex-col overflow-hidden p-0">
            <div className="flex flex-col gap-2 border-b p-3">
              <div className="relative">
                <SearchIcon className="text-muted-foreground absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2" aria-hidden="true" />
                <Input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search queue..."
                  className="h-8 pl-8 text-sm"
                  aria-label="Search the handoff queue"
                />
              </div>
              <p className="text-muted-foreground text-xs">
                {displayed.length} {status}
              </p>
              <div className="flex gap-2">
                <Select value={reasonFilter} onValueChange={setReasonFilter}>
                  <SelectTrigger className="h-7 flex-1 text-xs" aria-label="Filter by reason">
                    <SelectValue placeholder="Reason" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">All reasons</SelectItem>
                    {reasons.map((r) => (
                      <SelectItem key={r} value={r} className="max-w-56 truncate">
                        {r}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Select value={assigneeFilter} onValueChange={setAssigneeFilter}>
                  <SelectTrigger className="h-7 flex-1 text-xs" aria-label="Filter by assignee">
                    <SelectValue placeholder="Assignee" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">All assignees</SelectItem>
                    {assignees.map((a) => (
                      <SelectItem key={a} value={a}>
                        {a}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
            <CardContent className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto py-3">
              {newCount > 0 && (
                <button
                  type="button"
                  onClick={() => setFrozenIds(queue.data!.map((h) => h.id))}
                  className="bg-primary text-primary-foreground hover:bg-primary-hover shrink-0 rounded-md px-2.5 py-1.5 text-xs font-medium"
                >
                  {newCount} new escalation{newCount === 1 ? '' : 's'} -- show
                </button>
              )}
              {displayed.length === 0 ? (
                <p className="text-muted-foreground p-2 text-center text-xs">No handoffs match these filters.</p>
              ) : (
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
              )}
              {queue.hasNextPage && (
                <button
                  type="button"
                  onClick={handleLoadMore}
                  disabled={queue.isFetchingNextPage}
                  className="text-muted-foreground hover:text-foreground hover:bg-accent/40 shrink-0 rounded-md px-2.5 py-1.5 text-xs font-medium disabled:opacity-60"
                >
                  {queue.isFetchingNextPage ? 'Loading more...' : 'Load more'}
                </button>
              )}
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

          <Card className="hidden max-h-[calc(100vh-14rem)] overflow-hidden p-0 lg:block">
            {selected ? (
              <CustomerPanel
                handoff={selected}
                conversation={conversationForPanel.data}
                agentName={agentName}
                claimPending={claim.isPending}
                resolvePending={resolve.isPending}
                onClaim={() =>
                  claim.mutate(
                    { handoffId: selected.id, agentName },
                    {
                      onSuccess: () => {
                        setStatus('claimed')
                        setFrozenIds(null)
                        setSelectedId(selected.id)
                      },
                    },
                  )
                }
                onResolve={() =>
                  resolve.mutate(
                    { handoffId: selected.id, handBackToBot: false },
                    { onSuccess: () => { toast.success('Resolved'); void queue.refetch() } },
                  )
                }
              />
            ) : (
              <div className="text-muted-foreground flex h-full items-center justify-center p-8 text-sm">
                No conversation selected.
              </div>
            )}
          </Card>
        </div>
      )}
    </div>
  )
}
