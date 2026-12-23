import { useQuery } from '@tanstack/react-query'

import { apiClient } from '@/api/client'
import type { components } from '@/api/schema'

type ReadyResponse = components['schemas']['ReadyResponse']

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: async () => {
      const { data, error } = await apiClient.GET('/health')
      if (error) throw new Error('Failed to reach /health')
      return data
    },
    refetchInterval: 15_000,
  })
}

export function useReady() {
  return useQuery({
    queryKey: ['ready'],
    queryFn: async (): Promise<ReadyResponse> => {
      // /ready intentionally returns a meaningful JSON body on both 200 and
      // 503 -- read it directly rather than through apiClient, whose
      // data/error split is keyed on HTTP status, not on whether there's a
      // useful body.
      const res = await fetch(`${API_BASE_URL}/ready`)
      const body = (await res.json()) as ReadyResponse
      return body
    },
    refetchInterval: 15_000,
  })
}
