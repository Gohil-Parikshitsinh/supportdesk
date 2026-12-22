import { LogOutIcon, MoonIcon, PaletteIcon, SunIcon } from 'lucide-react'
import { Link } from 'react-router-dom'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/hooks/useAuth'
import { useMe } from '@/hooks/useMe'
import { useTheme } from '@/hooks/useTheme'

export function Topbar() {
  const { signOut } = useAuth()
  const { theme, toggleTheme } = useTheme()
  const me = useMe()

  return (
    <header className="flex h-14 shrink-0 items-center justify-between gap-4 border-b px-4">
      <div className="flex items-center gap-2 text-sm">
        {me.isLoading && <span className="text-muted-foreground">Loading tenant...</span>}
        {me.isError && <Badge variant="destructive">Key invalid</Badge>}
        {me.data && (
          <>
            <span className="font-medium">{me.data.tenant_name}</span>
            <Badge variant="outline" className="font-mono">
              {me.data.tenant_slug}
            </Badge>
            {me.data.scopes.map((scope) => (
              <Badge key={scope} variant="secondary">
                {scope}
              </Badge>
            ))}
          </>
        )}
      </div>
      <div className="flex items-center gap-2">
        <Button variant="ghost" size="icon" asChild aria-label="Styleguide">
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
        <Button variant="ghost" size="sm" onClick={signOut}>
          <LogOutIcon />
          Sign out
        </Button>
      </div>
    </header>
  )
}
