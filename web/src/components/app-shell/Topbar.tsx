import { LogOutIcon, MenuIcon, MoonIcon, PaletteIcon, SunIcon } from 'lucide-react'
import { Link } from 'react-router-dom'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/hooks/useAuth'
import { useMe } from '@/hooks/useMe'
import { useTheme } from '@/hooks/useTheme'

export function Topbar({ onOpenMobileNav }: { onOpenMobileNav: () => void }) {
  const { signOut } = useAuth()
  const { theme, toggleTheme } = useTheme()
  const me = useMe()

  return (
    <header className="flex h-14 shrink-0 items-center justify-between gap-2 border-b px-3 sm:gap-4 sm:px-4">
      <div className="flex min-w-0 items-center gap-2 text-sm">
        <Button
          variant="ghost"
          size="icon"
          className="md:hidden"
          onClick={onOpenMobileNav}
          aria-label="Open navigation"
        >
          <MenuIcon />
        </Button>
        {me.isLoading && <span className="text-muted-foreground hidden sm:inline">Loading tenant...</span>}
        {me.isError && <Badge variant="destructive">Key invalid</Badge>}
        {me.data && (
          <>
            <span className="truncate font-medium">{me.data.tenant_name}</span>
            <Badge variant="outline" className="hidden font-mono sm:inline-flex">
              {me.data.tenant_slug}
            </Badge>
            {me.data.scopes.map((scope) => (
              <Badge key={scope} variant="secondary" className="hidden sm:inline-flex">
                {scope}
              </Badge>
            ))}
          </>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-1 sm:gap-2">
        <Button variant="ghost" size="icon" asChild aria-label="Styleguide" className="hidden sm:inline-flex">
          <Link to="/styleguide">
            <PaletteIcon />
          </Link>
        </Button>
        <Button
          variant="ghost"
          size="icon"
          onClick={toggleTheme}
          aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
        >
          {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
        </Button>
        <Button variant="ghost" size="sm" onClick={signOut} aria-label="Sign out">
          <LogOutIcon />
          <span className="hidden sm:inline">Sign out</span>
        </Button>
      </div>
    </header>
  )
}
