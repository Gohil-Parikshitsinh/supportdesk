import { CheckIcon, UserCheckIcon } from 'lucide-react'
import * as React from 'react'
import { Link } from 'react-router-dom'

import { ActionCallCard } from '@/components/chat/ActionCallCard'
import { Collapsible } from '@/components/common/Collapsible'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { useConversations } from '@/hooks/useConversations'
import { maskCustomerRef, formatRelativeTime } from '@/lib/format'

import type { ActionCall, ConversationDetail, HandoffItem } from '@/api/pending'

const NOTES_KEY_PREFIX = 'supportdesk.handoffNotes.'

function useLocalNote(conversationId: string) {
  const key = `${NOTES_KEY_PREFIX}${conversationId}`
  const [note, setNote] = React.useState(() => window.localStorage.getItem(key) ?? '')
  React.useEffect(() => {
    setNote(window.localStorage.getItem(key) ?? '')
  }, [key])
  const update = React.useCallback(
    (value: string) => {
      setNote(value)
      window.localStorage.setItem(key, value)
    },
    [key],
  )
  return [note, update] as const
}

/** True if any key in the action's args looks order-related -- there is
 * no dedicated "order" field/endpoint in the current contract, so the
 * Order section is derived from whatever the agent's own tool calls
 * already captured (PENDING backend: a real order-lookup contract would
 * replace this inference). */
function isOrderLike(action: ActionCall): boolean {
  return Object.keys(action.args).some((k) => /order/i.test(k)) || /order/i.test(action.tool_name)
}

export function CustomerPanel({
  handoff,
  conversation,
  agentName,
  onClaim,
  onResolve,
  claimPending,
  resolvePending,
}: {
  handoff: HandoffItem
  conversation: ConversationDetail | undefined
  agentName: string
  onClaim: () => void
  onResolve: () => void
  claimPending: boolean
  resolvePending: boolean
}) {
  const [note, setNote] = useLocalNote(handoff.conversation_id)
  const allConversations = useConversations()

  const actions = conversation?.actions ?? []
  const orderActions = actions.filter(isOrderLike)
  const isMine = handoff.status === 'claimed' && handoff.assigned_to === agentName

  const pastConversations = React.useMemo(() => {
    if (!handoff.customer_ref || !allConversations.data) return []
    return allConversations.data.filter((c) => c.customer_ref === handoff.customer_ref && c.id !== handoff.conversation_id)
  }, [allConversations.data, handoff.customer_ref, handoff.conversation_id])

  return (
    <div className="flex h-full flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        <div className="mb-4">
          <p className="text-muted-foreground text-xs">Customer</p>
          <p className="font-mono font-medium" title="Masked for privacy -- see docs/DESIGN.md Wave 3">
            {maskCustomerRef(handoff.customer_ref)}
          </p>
        </div>

        <Collapsible title="Order" defaultOpen>
          {orderActions.length > 0 ? (
            <div className="flex flex-col gap-2">
              {orderActions.map((action, i) => (
                <ActionCallCard key={i} action={action} />
              ))}
            </div>
          ) : (
            <p className="text-muted-foreground text-xs">No order linked to this conversation.</p>
          )}
        </Collapsible>

        <Collapsible title="Actions">
          {actions.length > 0 ? (
            <div className="flex flex-col gap-2">
              {actions.map((action) => (
                <ActionCallCard key={action.id} action={action} />
              ))}
            </div>
          ) : (
            <p className="text-muted-foreground text-xs">No actions taken yet.</p>
          )}
        </Collapsible>

        <Collapsible title="Notes">
          {/* PENDING (backend): notes are local-only (`localStorage`,
              keyed by conversation id) -- there's no endpoint yet to
              persist a note against a handoff/conversation, so it is
              not shared between agents or devices. */}
          <Textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Private note to yourself about this customer (not shared with other agents yet -- see PENDING)"
            rows={3}
            className="text-xs"
            aria-label="Notes about this customer"
          />
        </Collapsible>

        <Collapsible title="Past conversations">
          {pastConversations.length > 0 ? (
            <ul className="flex flex-col gap-1.5">
              {pastConversations.map((c) => (
                <li key={c.id}>
                  <Link to={`/conversations/${c.id}`} className="hover:bg-accent/40 flex flex-col rounded-md px-2 py-1.5">
                    <span className="truncate text-xs font-medium">{c.last_message_preview ?? 'No messages'}</span>
                    <span className="text-muted-foreground text-[10px]">{formatRelativeTime(c.updated_at)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-muted-foreground text-xs">No other conversations from this customer.</p>
          )}
        </Collapsible>
      </div>

      <div className="shrink-0 border-t p-3">
        {handoff.status === 'open' && (
          <Button className="w-full" onClick={onClaim} disabled={claimPending}>
            <UserCheckIcon /> Claim
          </Button>
        )}
        {isMine && (
          <Button className="w-full" onClick={onResolve} disabled={resolvePending}>
            <CheckIcon /> Resolve
          </Button>
        )}
        {handoff.status === 'claimed' && !isMine && (
          <p className="text-muted-foreground text-center text-xs">Claimed by {handoff.assigned_to}</p>
        )}
        {handoff.status === 'resolved' && <p className="text-muted-foreground text-center text-xs">Resolved</p>}
      </div>
    </div>
  )
}
