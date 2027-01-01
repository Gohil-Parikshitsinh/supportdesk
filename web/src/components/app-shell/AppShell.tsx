import { Navigate, Outlet } from 'react-router-dom'

import { Sidebar } from '@/components/app-shell/Sidebar'
import { Topbar } from '@/components/app-shell/Topbar'
import { CommandPalette } from '@/components/common/CommandPalette'
import { useAuth } from '@/hooks/useAuth'

/** Wave 3 (W3B-004): the icon rail (`Sidebar`) is responsive on its own
 * now -- a static 72px column at `sm:` and up, a horizontal bar under
 * 640px -- so the shell no longer needs an off-canvas drawer/backdrop or
 * a "open mobile nav" button in `Topbar`; it just stacks the rail above
 * the content on narrow screens. */
export function AppShell() {
  const { apiKey } = useAuth()

  if (!apiKey) return <Navigate to="/sign-in" replace />

  return (
    <div className="flex h-screen flex-col sm:flex-row">
      <CommandPalette />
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
