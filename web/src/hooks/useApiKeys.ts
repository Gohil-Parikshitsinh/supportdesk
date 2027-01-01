import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiClient, authHeader } from '@/api/client'
import type { components } from '@/api/schema'

type ApiKeyResponse = components['schemas']['ApiKeyResponse']
type ApiKeyCreatedResponse = components['schemas']['ApiKeyCreatedResponse']
type ApiKeyCreateRequest = components['schemas']['ApiKeyCreateRequest']

const API_KEYS_QUERY_KEY = ['api-keys'] as const

export function useApiKeys() {
  return useQuery({
    queryKey: API_KEYS_QUERY_KEY,
    queryFn: async (): Promise<ApiKeyResponse[]> => {
      const { data, error } = await apiClient.GET('/v1/api-keys', { headers: authHeader() })
      if (error) throw new Error('Failed to load API keys')
      return data
    },
  })
}

export function useCreateApiKey() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: ApiKeyCreateRequest): Promise<ApiKeyCreatedResponse> => {
      const { data, error } = await apiClient.POST('/v1/api-keys', { headers: authHeader(), body })
      if (error) throw new Error('Failed to create API key')
      return data
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: API_KEYS_QUERY_KEY })
    },
  })
}

export function useRevokeApiKey() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (id: string) => {
      const { error } = await apiClient.DELETE('/v1/api-keys/{key_id}', {
        headers: authHeader(),
        params: { path: { key_id: id } },
      })
      if (error) throw new Error('Failed to revoke API key')
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: API_KEYS_QUERY_KEY })
    },
  })
}
