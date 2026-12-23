import { LogOutIcon, MoonIcon, PaletteIcon, SearchIcon, SunIcon } from 'lucide-react'
import { Link } from 'react-router-dom'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { DemoTenantSwitcher } from '@/components/common/DemoTenantSwitcher'
import { openCommandPalette } from '@/components/common/CommandPalette'
import { useAuth } from '@/hooks/useAuth'
import { useMe } from '@/hooks/useMe'
import { useTheme } from '@/hooks/useTheme'

/** Initials avatar for the signed-in tenant admin -- the brief's "top
 * bar: ... avatar" (there's no per-user identity in this product, only
 * a tenant-scoped admin key, so the avatar represents the tenant). */
function TenantAvatar({ name }: { name: string }) {
  const initials = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join('')
  return (
    <span
      className="bg-primary-tint text-primary flex size-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold"
      aria-hidden="true"
    >
      {initials || '?'}
    </span>
  )
}

export function Topbar() {
  const { apiKey, signOut } = useAuth()
  const { theme, toggleTheme } = useTheme()
  const me = useMe()

  return (
    <header className="flex h-14 shrink-0 items-center justify-between gap-2 border-b px-3 sm:gap-4 sm:px-4">
      <div className="flex min-w-0 items-center gap-2 text-sm">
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
        <Button
          variant="outline"
          size="sm"
          onClick={openCommandPalette}
          className="text-muted-foreground hidden gap-2 md:inline-flex"
        >
          <SearchIcon className="size-3.5" aria-hidden="true" />
          Jump to...
          <kbd className="bg-muted ml-1 rounded border px-1 text-[10px]">&#8984;K</kbd>
        </Button>
        <Button
          variant="ghost"
          size="icon"
          onClick={openCommandPalette}
          aria-label="Jump to a screen"
          className="md:hidden"
        >
          <SearchIcon />
        </Button>
        {apiKey && <DemoTenantSwitcher apiKey={apiKey} />}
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
        {me.data && <TenantAvatar name={me.data.tenant_name} />}
      </div>
    </header>
  )
}
