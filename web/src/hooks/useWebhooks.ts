import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { WebhookCreateRequest, WebhookDelivery, WebhookEndpoint, WebhookUpdateRequest } from '@/api/pending'
import { pendingRequest } from '@/api/pendingClient'

const WEBHOOKS_KEY = ['webhooks'] as const

export function useWebhooks() {
  return useQuery({
    queryKey: WEBHOOKS_KEY,
    queryFn: () => pendingRequest<WebhookEndpoint[]>('/v1/webhooks'),
  })
}

export function useCreateWebhook() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: WebhookCreateRequest) => pendingRequest<WebhookEndpoint>('/v1/webhooks', { method: 'POST', body }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: WEBHOOKS_KEY })
    },
  })
}

export function useUpdateWebhook() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: WebhookUpdateRequest }) =>
      pendingRequest<WebhookEndpoint>(`/v1/webhooks/${id}`, { method: 'PATCH', body: patch }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: WEBHOOKS_KEY })
    },
  })
}

export function useDeleteWebhook() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => pendingRequest<void>(`/v1/webhooks/${id}`, { method: 'DELETE' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: WEBHOOKS_KEY })
    },
  })
}

export function useWebhookDeliveries(webhookId: string | null) {
  return useQuery({
    queryKey: [...WEBHOOKS_KEY, webhookId, 'deliveries'],
    queryFn: () => pendingRequest<WebhookDelivery[]>(`/v1/webhooks/${webhookId}/deliveries`),
    enabled: webhookId !== null,
  })
}

export function useSendTestWebhook() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (webhookId: string) => pendingRequest<WebhookDelivery>(`/v1/webhooks/${webhookId}/test`, { method: 'POST' }),
    onSuccess: (_data, webhookId) => {
      void queryClient.invalidateQueries({ queryKey: [...WEBHOOKS_KEY, webhookId, 'deliveries'] })
    },
  })
}
