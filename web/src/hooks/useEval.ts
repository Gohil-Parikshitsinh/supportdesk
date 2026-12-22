import { useQuery } from '@tanstack/react-query'

import type { EvalRun } from '@/api/pending'
import { pendingRequest } from '@/api/pendingClient'

export function useLatestEvalRun() {
  return useQuery({
    queryKey: ['eval', 'latest'],
    queryFn: () => pendingRequest<EvalRun>('/v1/eval/runs/latest'),
  })
}
