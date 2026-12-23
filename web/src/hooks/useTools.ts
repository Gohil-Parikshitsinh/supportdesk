import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { ToolImportReport, ToolImportRequest, ToolPatchRequest, ToolSummary } from '@/api/pending'
import { pendingRequest } from '@/api/pendingClient'

const TOOLS_KEY = ['tools'] as const

export function useTools() {
  return useQuery({
    queryKey: TOOLS_KEY,
    queryFn: () => pendingRequest<ToolSummary[]>('/v1/tools'),
  })
}

export function useImportTools() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ToolImportRequest) =>
      pendingRequest<ToolImportReport>('/v1/tools/import', { method: 'POST', body }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: TOOLS_KEY })
    },
  })
}

export function usePatchTool() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: ToolPatchRequest }) =>
      pendingRequest<ToolSummary>(`/v1/tools/${id}`, { method: 'PATCH', body: patch }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: TOOLS_KEY })
    },
  })
}

export function useSetToolSecret() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, value }: { id: string; value: string }) =>
      pendingRequest<void>(`/v1/tools/${id}/secret`, { method: 'PUT', body: { value } }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: TOOLS_KEY })
    },
  })
}
