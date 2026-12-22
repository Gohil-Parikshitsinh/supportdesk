import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { ConversationDetail, ConversationSummary } from '@/api/pending'
import { pendingRequest } from '@/api/pendingClient'

// PENDING (docs/DECISIONS.md P3-010): the handoff queue is modelled as
// `GET /v1/conversations?status=escalated`, each with an embedded
// `handoff` object; there is no separate `/v1/handoffs` list endpoint in
// the given contract.
const HANDOFFS_KEY = ['conversations', 'escalated'] as const

export function useHandoffQueue() {
  return useQuery({
    queryKey: HANDOFFS_KEY,
    queryFn: () => pendingRequest<ConversationSummary[]>('/v1/conversations', { query: { status: 'escalated' } }),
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
    onSuccess: (data) => invalidateHandoffs(queryClient, data.id),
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
    onSuccess: (data) => invalidateHandoffs(queryClient, data.id),
  })
}
