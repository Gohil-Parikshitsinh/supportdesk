import * as React from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'

import { Sidebar } from '@/components/app-shell/Sidebar'
import { Topbar } from '@/components/app-shell/Topbar'
import { CommandPalette } from '@/components/common/CommandPalette'
import { useAuth } from '@/hooks/useAuth'

export function AppShell() {
  const { apiKey } = useAuth()
  const location = useLocation()
  const [mobileNavOpen, setMobileNavOpen] = React.useState(false)

  // Close the mobile nav drawer whenever the route changes (picking a
  // link should dismiss it, not leave it open over the new page).
  React.useEffect(() => {
    setMobileNavOpen(false)
  }, [location.pathname])

  if (!apiKey) return <Navigate to="/sign-in" replace />

  return (
    <div className="flex h-screen">
      <CommandPalette />
      {/* Mobile (<768px): the sidebar becomes an off-canvas drawer over a
          dimmed backdrop, opened by Topbar's menu button -- at md: and up
          it's always visible as a static column (see Sidebar.tsx). */}
      {mobileNavOpen && (
        <button
          type="button"
          aria-label="Close navigation"
          onClick={() => setMobileNavOpen(false)}
          className="fixed inset-0 z-30 bg-black/50 md:hidden"
        />
      )}
      <div
        className={`fixed inset-y-0 left-0 z-40 transition-transform md:static md:translate-x-0 ${
          mobileNavOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <Sidebar />
      </div>
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar onOpenMobileNav={() => setMobileNavOpen(true)} />
        <main className="min-w-0 flex-1 overflow-y-auto p-6">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
