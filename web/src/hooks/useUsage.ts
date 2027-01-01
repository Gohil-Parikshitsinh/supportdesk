import { useQuery } from '@tanstack/react-query'

import type { UsageResponse } from '@/api/pending'
import { pendingRequest } from '@/api/pendingClient'

export function useUsage(from: string, to: string) {
  return useQuery({
    queryKey: ['usage', from, to],
    queryFn: () => pendingRequest<UsageResponse>('/v1/usage', { query: { from, to } }),
  })
}
