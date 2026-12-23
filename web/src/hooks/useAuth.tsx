import { useQueryClient } from '@tanstack/react-query'
import * as React from 'react'

import { getStoredApiKey, setStoredApiKey } from '@/api/client'

interface AuthContextValue {
  apiKey: string | null
  signIn: (key: string) => void
  signOut: () => void
}

const AuthContext = React.createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [apiKey, setApiKey] = React.useState<string | null>(() => getStoredApiKey())
  const queryClient = useQueryClient()

  const signIn = React.useCallback(
    (key: string) => {
      setStoredApiKey(key)
      setApiKey(key)
      // W4C-003 (item 19, Wave 4 Codex finding PR #3): none of this
      // app's query keys (e.g. `['handoffs', status]`, see
      // `useHandoffs.ts`) include a tenant identifier, so switching
      // tenants via `DemoTenantSwitcher` (which calls `signIn` again
      // with a *different* tenant's key, same as this function) left
      // every previous tenant's cached data sitting under those same
      // keys -- stale data from tenant A rendered (even if only
      // momentarily, while a background refetch was in flight) right
      // after switching to tenant B. `signOut` below already clears the
      // cache for exactly this reason; `signIn` needs the same
      // treatment since it's also the tenant-switch path, not just the
      // initial-sign-in one (where there's nothing cached to clear yet
      // anyway, so this is a no-op there).
      queryClient.clear()
    },
    [queryClient],
  )

  const signOut = React.useCallback(() => {
    setStoredApiKey(null)
    setApiKey(null)
    queryClient.clear()
  }, [queryClient])

  const value = React.useMemo(() => ({ apiKey, signIn, signOut }), [apiKey, signIn, signOut])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const ctx = React.useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within an AuthProvider')
  return ctx
}
