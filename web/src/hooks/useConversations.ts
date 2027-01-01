import { useQuery } from '@tanstack/react-query'

import type { ConversationDetail, ConversationListResponse, ConversationStatus } from '@/api/pending'
import { pendingRequest } from '@/api/pendingClient'

export function useConversations(status?: ConversationStatus) {
  return useQuery({
    queryKey: ['conversations', status ?? 'all'],
    queryFn: async () => {
      const page = await pendingRequest<ConversationListResponse>('/v1/conversations', {
        query: { status },
      })
      return page.conversations
    },
  })
}

export function useConversation(id: string | undefined) {
  return useQuery({
    queryKey: ['conversations', 'detail', id],
    queryFn: () => pendingRequest<ConversationDetail>(`/v1/conversations/${id}`),
    enabled: Boolean(id),
  })
}
