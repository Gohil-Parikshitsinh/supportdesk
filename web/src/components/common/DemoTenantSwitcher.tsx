import { CheckIcon, ChevronsUpDownIcon } from 'lucide-react'
import { useNavigate } from 'react-router-dom'

import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { useAuth } from '@/hooks/useAuth'
import { DEMO_TENANTS, demoTenantForKey } from '@/lib/demoTenants'

/** Lets anyone exploring the demo flip between the three seeded demo
 * tenants without signing out -- shown in the Topbar only while signed
 * in with one of their keys (never for a tenant's own real key). See
 * docs/DESIGN.md UI-103. */
export function DemoTenantSwitcher({ apiKey }: { apiKey: string }) {
  const { signIn } = useAuth()
  const navigate = useNavigate()
  const current = demoTenantForKey(apiKey)
  if (!current) return null

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm" className="gap-1.5">
          Demo: {current.name}
          <ChevronsUpDownIcon className="size-3.5" aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64">
        {DEMO_TENANTS.map((tenant) => (
          <DropdownMenuItem
            key={tenant.slug}
            onSelect={() => {
              signIn(tenant.adminKey)
              navigate('/overview')
            }}
          >
            {tenant.slug === current.slug ? (
              <CheckIcon className="size-3.5" aria-hidden="true" />
            ) : (
              <span className="size-3.5" />
            )}
            <div className="min-w-0">
              <p className="truncate">{tenant.name}</p>
              <p className="text-muted-foreground truncate text-xs">{tenant.blurb}</p>
            </div>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
