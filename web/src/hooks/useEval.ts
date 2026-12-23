import { useQuery } from '@tanstack/react-query'

import type { EvalRun } from '@/api/pending'
import { pendingRequest } from '@/api/pendingClient'

export function useLatestEvalRun(scope: 'tenant' | 'platform' = 'tenant') {
  return useQuery({
    queryKey: ['eval', 'latest', scope],
    queryFn: () => pendingRequest<EvalRun>('/v1/eval/runs/latest', { query: { scope } }),
  })
}
