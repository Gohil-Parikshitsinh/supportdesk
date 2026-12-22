import { ArrowLeftIcon } from 'lucide-react'
import { Link, Navigate, useParams } from 'react-router-dom'

import { Badge } from '@/components/ui/badge'
import { ErrorState } from '@/components/common/ErrorState'
import { PageHeader } from '@/components/common/PageHeader'
import { Transcript } from '@/components/conversations/Transcript'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { useConversation } from '@/hooks/useConversations'

export function ConversationDetailPage() {
  const { id } = useParams<{ id: string }>()
  const conversation = useConversation(id)

  if (!id) return <Navigate to="/conversations" replace />

  return (
    <div className="flex flex-col gap-6">
      <Button variant="ghost" size="sm" asChild className="w-fit">
        <Link to="/conversations">
          <ArrowLeftIcon /> Back to conversations
        </Link>
      </Button>

      {conversation.isLoading && <Skeleton className="h-96" />}
      {conversation.isError && (
        <ErrorState message="Couldn't load this conversation." onRetry={() => void conversation.refetch()} />
      )}

      {conversation.data && (
        <>
          <PageHeader
            title={conversation.data.conversation.customer_label}
            description={`Status: ${conversation.data.conversation.status}`}
            actions={
              conversation.data.conversation.status === 'handoff' && (
                <Badge variant="destructive">Escalated</Badge>
              )
            }
          />
          <Card>
            <CardContent className="py-6">
              <Transcript messages={conversation.data.messages} />
            </CardContent>
          </Card>
        </>
      )}
    </div>
  )
}
