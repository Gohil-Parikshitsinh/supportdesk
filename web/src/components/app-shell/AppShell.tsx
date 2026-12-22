import { Navigate, Outlet } from 'react-router-dom'

import { Sidebar } from '@/components/app-shell/Sidebar'
import { Topbar } from '@/components/app-shell/Topbar'
import { useAuth } from '@/hooks/useAuth'

export function AppShell() {
  const { apiKey } = useAuth()

  if (!apiKey) return <Navigate to="/sign-in" replace />

  return (
    <div className="flex h-screen">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar />
        <main className="min-w-0 flex-1 overflow-y-auto p-6">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
