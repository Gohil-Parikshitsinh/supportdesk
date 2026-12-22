import { useState } from 'react'

import { setStoredApiKey, getStoredApiKey } from '@/api/client'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useHealth, useReady } from '@/hooks/useHealth'
import { useMe } from '@/hooks/useMe'

function StatusBadge({ ok }: { ok: boolean | undefined }) {
  if (ok === undefined) return <Badge variant="secondary">checking...</Badge>
  return ok ? (
    <Badge variant="success">ok</Badge>
  ) : (
    <Badge variant="destructive">down</Badge>
  )
}

function HealthCard() {
  const health = useHealth()
  const ready = useReady()

  return (
    <Card>
      <CardHeader>
        <CardTitle>System status</CardTitle>
        <CardDescription>GET /health and GET /ready, polled every 15s</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex items-center justify-between text-sm">
          <span className="text-muted-foreground">/health</span>
          <StatusBadge ok={health.data?.status === 'ok'} />
        </div>
        <div className="flex items-center justify-between text-sm">
          <span className="text-muted-foreground">/ready &middot; database</span>
          <StatusBadge ok={ready.data?.checks.database?.ok} />
        </div>
        <div className="flex items-center justify-between text-sm">
          <span className="text-muted-foreground">/ready &middot; redis</span>
          <StatusBadge ok={ready.data?.checks.redis?.ok} />
        </div>
      </CardContent>
    </Card>
  )
}

function MeCard() {
  const [draftKey, setDraftKey] = useState('')
  const [storedKey, setStoredKeyState] = useState(getStoredApiKey())
  const me = useMe()

  function handleSave() {
    setStoredApiKey(draftKey || null)
    setStoredKeyState(draftKey || null)
    setDraftKey('')
  }

  function handleClear() {
    setStoredApiKey(null)
    setStoredKeyState(null)
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>GET /v1/me</CardTitle>
        <CardDescription>
          Enter an API key (from `make seed`, or POST /v1/api-keys) to see what it resolves to.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor="api-key">API key</Label>
          <Input
            id="api-key"
            type="password"
            placeholder="sd_live_... or sd_pub_..."
            value={draftKey}
            onChange={(e) => setDraftKey(e.target.value)}
          />
        </div>

        {storedKey && (
          <div className="rounded-md border p-3 text-sm">
            {me.isLoading && <p className="text-muted-foreground">Loading...</p>}
            {me.isError && (
              <p className="text-destructive">{(me.error as Error).message}</p>
            )}
            {me.data && (
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
                <dt className="text-muted-foreground">Tenant</dt>
                <dd>
                  {me.data.tenant_name} ({me.data.tenant_slug})
                </dd>
                <dt className="text-muted-foreground">Tenant ID</dt>
                <dd className="font-mono text-xs">{me.data.tenant_id}</dd>
                <dt className="text-muted-foreground">Key ID</dt>
                <dd className="font-mono text-xs">{me.data.key_id}</dd>
                <dt className="text-muted-foreground">Scopes</dt>
                <dd className="flex gap-1">
                  {me.data.scopes.map((scope) => (
                    <Badge key={scope} variant="outline">
                      {scope}
                    </Badge>
                  ))}
                </dd>
              </dl>
            )}
          </div>
        )}
      </CardContent>
      <CardFooter className="gap-2">
        <Button onClick={handleSave} disabled={!draftKey}>
          Save key
        </Button>
        <Button variant="outline" onClick={handleClear} disabled={!storedKey}>
          Clear
        </Button>
      </CardFooter>
    </Card>
  )
}

export function HomePage() {
  return (
    <div className="mx-auto flex max-w-2xl flex-col gap-6 p-8">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">SupportDesk</h1>
        <p className="text-muted-foreground text-sm">
          Phase 0 foundation smoke test -- health, readiness, and API key auth.
        </p>
      </header>
      <HealthCard />
      <MeCard />
    </div>
  )
}
