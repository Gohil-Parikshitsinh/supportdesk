import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type {
  ActiveConfigResponse,
  ConfigCreateRequest,
  ConfigValidateResponse,
  ConfigVersion,
} from '@/api/pending'
import { pendingRequest } from '@/api/pendingClient'

const ACTIVE_CONFIG_KEY = ['config', 'active'] as const
const VERSIONS_KEY = ['config', 'versions'] as const

export function useActiveConfig() {
  return useQuery({
    queryKey: ACTIVE_CONFIG_KEY,
    queryFn: () => pendingRequest<ActiveConfigResponse>('/v1/config'),
    retry: false,
  })
}

export function useConfigVersions() {
  return useQuery({
    queryKey: VERSIONS_KEY,
    queryFn: () => pendingRequest<ConfigVersion[]>('/v1/config/versions'),
  })
}

export function useConfigVersion(version: number | null) {
  return useQuery({
    queryKey: [...VERSIONS_KEY, version],
    queryFn: () => pendingRequest<ConfigVersion>(`/v1/config/versions/${version}`),
    enabled: version !== null,
  })
}

/** Debounced on the caller's side (ConfigEditor): fires at most once per
 * ~500ms of typing pause, never on every keystroke. */
export function useValidateConfig() {
  return useMutation({
    mutationFn: (yaml_text: string) =>
      pendingRequest<ConfigValidateResponse>('/v1/config/validate', { method: 'POST', body: { yaml_text } }),
  })
}

export function useSaveConfig() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ConfigCreateRequest) => pendingRequest<ConfigVersion>('/v1/config', { method: 'POST', body }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: VERSIONS_KEY })
    },
  })
}

export function useActivateConfigVersion() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (version: number) =>
      pendingRequest<ConfigVersion>(`/v1/config/versions/${version}/activate`, { method: 'POST' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: VERSIONS_KEY })
      void queryClient.invalidateQueries({ queryKey: ACTIVE_CONFIG_KEY })
    },
  })
}
