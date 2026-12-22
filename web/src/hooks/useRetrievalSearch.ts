import { useMutation } from '@tanstack/react-query'

import type { RetrievalSearchRequest, RetrievalSearchResponse } from '@/api/pending'
import { pendingRequest } from '@/api/pendingClient'

export function useRetrievalSearch() {
  return useMutation({
    mutationFn: (body: RetrievalSearchRequest) =>
      pendingRequest<RetrievalSearchResponse>('/v1/retrieval/search', { method: 'POST', body }),
  })
}
