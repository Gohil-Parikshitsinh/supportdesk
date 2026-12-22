import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { DocumentCreatedResponse, DocumentSummary } from '@/api/pending'
import { pendingRequest } from '@/api/pendingClient'

const DOCUMENTS_KEY = ['documents'] as const

export function useDocuments() {
  return useQuery({
    queryKey: DOCUMENTS_KEY,
    queryFn: () => pendingRequest<DocumentSummary[]>('/v1/documents'),
    // Poll while anything is still uploaded/processing so status updates
    // (e.g. processing -> ready) show up without a manual refresh.
    refetchInterval: (query) => {
      const data = query.state.data
      const stillWorking = data?.some((d) => d.status === 'uploaded' || d.status === 'processing')
      return stillWorking ? 1_500 : false
    },
  })
}

export function useUploadDocument() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (file: File) => {
      const formData = new FormData()
      formData.append('file', file)
      return pendingRequest<DocumentCreatedResponse>('/v1/documents', { method: 'POST', formData })
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEY })
    },
  })
}

export function useDeleteDocument() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => pendingRequest<void>(`/v1/documents/${id}`, { method: 'DELETE' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEY })
    },
  })
}
