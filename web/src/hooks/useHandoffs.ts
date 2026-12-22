import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { ConversationDetail, ConversationListResponse } from '@/api/pending'
import { pendingRequest } from '@/api/pendingClient'

// PENDING (docs/DECISIONS.md P3-010, still true in Phase 4): the handoff
// queue is modelled as `GET /v1/conversations?status=handoff`, each with
// an embedded `handoff` object (mocked-only -- see the `Handoff` doc
// comment in @/api/pending); there is no real `/v1/handoffs` list
// endpoint yet (Phase 5).
const HANDOFFS_KEY = ['conversations', 'handoff'] as const

export function useHandoffQueue() {
  return useQuery({
    queryKey: HANDOFFS_KEY,
    queryFn: async () => {
      const page = await pendingRequest<ConversationListResponse>('/v1/conversations', {
        query: { status: 'handoff' },
      })
      return page.conversations
    },
    refetchInterval: 5_000,
  })
}

function invalidateHandoffs(queryClient: ReturnType<typeof useQueryClient>, conversationId?: string) {
  void queryClient.invalidateQueries({ queryKey: HANDOFFS_KEY })
  void queryClient.invalidateQueries({ queryKey: ['conversations'] })
  if (conversationId) void queryClient.invalidateQueries({ queryKey: ['conversations', 'detail', conversationId] })
}

export function useClaimHandoff() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (handoffId: string) =>
      pendingRequest<ConversationDetail>(`/v1/handoffs/${handoffId}/claim`, { method: 'POST' }),
    onSuccess: (data: ConversationDetail) => invalidateHandoffs(queryClient, data.conversation.id),
  })
}

export function useReplyToHandoff() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ handoffId, content, conversationId }: { handoffId: string; content: string; conversationId: string }) =>
      pendingRequest(`/v1/handoffs/${handoffId}/reply`, { method: 'POST', body: { content } }).then(() => conversationId),
    onSuccess: (conversationId) => invalidateHandoffs(queryClient, conversationId),
  })
}

export function useResolveHandoff() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ handoffId, handBackToBot }: { handoffId: string; handBackToBot: boolean }) =>
      pendingRequest<ConversationDetail>(`/v1/handoffs/${handoffId}/resolve`, {
        method: 'POST',
        body: { hand_back_to_bot: handBackToBot },
      }),
    onSuccess: (data: ConversationDetail) => invalidateHandoffs(queryClient, data.conversation.id),
  })
}
