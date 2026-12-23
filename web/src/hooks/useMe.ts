import { useQuery } from '@tanstack/react-query'

import { apiClient, authHeader } from '@/api/client'
import type { components } from '@/api/schema'
import { useAuth } from '@/hooks/useAuth'

type ErrorResponse = components['schemas']['ErrorResponse']

function isErrorResponse(value: unknown): value is ErrorResponse {
  return (
    typeof value === 'object' &&
    value !== null &&
    'error' in value &&
    typeof (value as { error?: unknown }).error === 'object'
  )
}

export function useMe() {
  const { apiKey } = useAuth()

  return useQuery({
    queryKey: ['me', apiKey],
    enabled: Boolean(apiKey),
    queryFn: async () => {
      const { data, error, response } = await apiClient.GET('/v1/me', {
        headers: authHeader(),
      })
      if (error) {
        const message = isErrorResponse(error)
          ? error.error.message
          : `Request failed (${response.status})`
        throw new Error(message)
      }
      return data
    },
    retry: false,
  })
}
