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
    },
    [],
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
