import { MessagesSquareIcon } from 'lucide-react'
import * as React from 'react'
import { Link } from 'react-router-dom'

import { Badge } from '@/components/ui/badge'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { PageHeader } from '@/components/common/PageHeader'
import { Card, CardContent } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useConversations } from '@/hooks/useConversations'

import type { ConversationStatus } from '@/api/pending'

const STATUS_VARIANT: Record<ConversationStatus, 'default' | 'secondary' | 'destructive'> = {
  open: 'secondary',
  escalated: 'destructive',
  resolved: 'default',
}

export function ConversationsPage() {
  const [status, setStatus] = React.useState<ConversationStatus | 'all'>('all')
  const conversations = useConversations(status === 'all' ? undefined : status)

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Conversations" description="Every conversation the agent has handled." />

      <Tabs value={status} onValueChange={(v) => setStatus(v as ConversationStatus | 'all')}>
        <TabsList>
          <TabsTrigger value="all">All</TabsTrigger>
          <TabsTrigger value="open">Open</TabsTrigger>
          <TabsTrigger value="escalated">Escalated</TabsTrigger>
          <TabsTrigger value="resolved">Resolved</TabsTrigger>
        </TabsList>
      </Tabs>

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
                    className="hover:bg-accent/40 flex items-center justify-between gap-4 rounded-md px-2 py-3"
                  >
                    <div className="min-w-0">
                      <p className="font-medium">{conversation.customer_label}</p>
                      <p className="text-muted-foreground truncate text-sm">{conversation.last_message_preview}</p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <Badge variant={STATUS_VARIANT[conversation.status]}>{conversation.status}</Badge>
                      <time className="text-muted-foreground text-xs">
                        {new Date(conversation.last_message_at).toLocaleString()}
                      </time>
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
