import { MessagesSquareIcon } from 'lucide-react'
import * as React from 'react'
import { Link } from 'react-router-dom'

import { Badge } from '@/components/ui/badge'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { PageHeader } from '@/components/common/PageHeader'
import { SegmentedControl } from '@/components/common/SegmentedControl'
import { Card, CardContent } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { useConversations } from '@/hooks/useConversations'
import { formatRelativeTime } from '@/lib/format'

import type { ConversationStatus } from '@/api/pending'

const STATUS_VARIANT: Record<ConversationStatus, 'default' | 'secondary' | 'destructive'> = {
  bot: 'secondary',
  handoff: 'destructive',
  closed: 'default',
}

// The filter tab above reads "Escalated" (what a support admin calls a
// conversation the bot handed off) -- the row badge used the raw
// `handoff` status enum value instead, which looks like a different
// state to anyone matching the two up. Same label, both places.
const STATUS_LABEL: Record<ConversationStatus, string> = {
  bot: 'Bot',
  handoff: 'Escalated',
  closed: 'Closed',
}

export function ConversationsPage() {
  const [status, setStatus] = React.useState<ConversationStatus | 'all'>('all')
  const conversations = useConversations(status === 'all' ? undefined : status)

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Conversations" description="Every conversation the agent has handled." />

      <SegmentedControl
        label="Filter by status"
        value={status}
        onChange={setStatus}
        options={[
          { value: 'all', label: 'All' },
          { value: 'bot', label: 'Bot' },
          { value: 'handoff', label: 'Escalated' },
          { value: 'closed', label: 'Closed' },
        ]}
      />

      <Card>
        <CardContent className="py-4">
          {conversations.isLoading && (
            <div className="flex flex-col gap-2">
              {Array.from({ length: 3 }, (_, i) => (
                <Skeleton key={i} className="h-12" />
              ))}
            </div>
          )}
          {conversations.isError && (
            <ErrorState message="Couldn't load conversations." onRetry={() => void conversations.refetch()} />
          )}
          {conversations.data && conversations.data.length === 0 && (
            <EmptyState icon={MessagesSquareIcon} title="No conversations yet" />
          )}
          {conversations.data && conversations.data.length > 0 && (
            <ol className="flex flex-col divide-y">
              {conversations.data.map((conversation) => (
                <li key={conversation.id}>
                  <Link
                    to={`/conversations/${conversation.id}`}
                    className="hover:bg-accent/40 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 rounded-md px-2 py-3"
                  >
                    <div className="min-w-0 flex-1 basis-48">
                      <p className="truncate font-medium">{conversation.customer_label}</p>
                      <p className="text-muted-foreground truncate text-sm">{conversation.last_message_preview}</p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <Badge variant={STATUS_VARIANT[conversation.status]}>{STATUS_LABEL[conversation.status]}</Badge>
                      {conversation.last_message_at && (
                        <time
                          dateTime={conversation.last_message_at}
                          title={new Date(conversation.last_message_at).toLocaleString()}
                          className="text-muted-foreground text-xs whitespace-nowrap"
                        >
                          {formatRelativeTime(conversation.last_message_at)}
                        </time>
                      )}
                    </div>
                  </Link>
                </li>
              ))}
            </ol>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
