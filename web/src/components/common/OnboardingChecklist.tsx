import { Link } from 'react-router-dom'
import * as React from 'react'
import { CheckIcon, XIcon } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Progress } from '@/components/ui/progress'
import { useActiveConfig } from '@/hooks/useConfig'
import { useAuth } from '@/hooks/useAuth'
import { useConversations } from '@/hooks/useConversations'
import { useDocuments } from '@/hooks/useDocuments'
import { useTools } from '@/hooks/useTools'
import { cn } from '@/lib/utils'

// W4C-005 (item 21, Wave 4 Codex finding PR #3): these used to be plain
// global keys -- dismissing the checklist (or ticking "I've installed
// it") as one tenant also, incorrectly, dismissed/ticked it for every
// other tenant signed into on the same browser (most visibly via
// `DemoTenantSwitcher`, which flips tenants without signing out, but
// also true for anyone with more than one real tenant's admin key).
// Scoped per tenant below by a one-way hash of the signed-in `apiKey`
// (`useAuth`) -- NOT the raw key: a Codex review on this PR correctly
// flagged that putting the full admin API key into a `localStorage` key
// *name* persists it (unlike the app's own `sessionStorage` credential,
// which clears on sign-out/tab close) where a later same-origin script,
// or anyone with access to that browser profile, could recover it. The
// hash is one-way (can't be turned back into the key) and still gives a
// stable per-tenant identifier with no extra network request.
const DISMISSED_KEY = 'supportdesk.onboardingDismissed'
const WIDGET_INSTALLED_KEY = 'supportdesk.widgetInstalledAck'

/** FNV-1a, 32-bit -- not cryptographic, but one-way for this purpose: a
 * stable, non-reversible identifier derived from the API key, safe to
 * persist in `localStorage` (unlike the key itself). No dependency, no
 * async `SubtleCrypto` round-trip needed for what's just a cache-key
 * suffix. */
function hashApiKey(value: string): string {
  let hash = 0x811c9dc5
  for (let i = 0; i < value.length; i += 1) {
    hash ^= value.charCodeAt(i)
    hash = Math.imul(hash, 0x01000193)
  }
  return (hash >>> 0).toString(16)
}

function dismissedKeyFor(apiKey: string) {
  return `${DISMISSED_KEY}.${hashApiKey(apiKey)}`
}

function widgetInstalledKeyFor(apiKey: string) {
  return `${WIDGET_INSTALLED_KEY}.${hashApiKey(apiKey)}`
}

interface Step {
  label: string
  description: string
  done: boolean
  to: string
  cta: string
}

/** Shown atop Overview until every step is done or the admin dismisses
 * it. "Tested in the playground" and "installed the widget" have no real
 * backend signal to check (no contract field for either) -- the
 * playground step is satisfied the moment a conversation exists at all
 * (closest real proxy), and the widget step is a manual acknowledgement
 * the admin ticks themselves, persisted locally. Both are called out
 * here and in the PR's PENDING section rather than faked as "detected
 * automatically". */
export function OnboardingChecklist() {
  const documents = useDocuments()
  const config = useActiveConfig()
  const tools = useTools()
  const conversations = useConversations()
  const { apiKey } = useAuth()
  const [dismissed, setDismissed] = React.useState(false)
  const [widgetAck, setWidgetAck] = React.useState(false)

  // Re-reads both flags whenever the signed-in tenant changes (not just
  // on mount): switching tenants (e.g. `DemoTenantSwitcher`) changes
  // `apiKey` without unmounting this component, so this re-syncs local
  // state from the *new* tenant's own keys instead of carrying over the
  // previous tenant's dismissed/ack state.
  React.useEffect(() => {
    if (!apiKey) return
    setDismissed(window.localStorage.getItem(dismissedKeyFor(apiKey)) === 'true')
    setWidgetAck(window.localStorage.getItem(widgetInstalledKeyFor(apiKey)) === 'true')
  }, [apiKey])

  const loading = documents.isLoading || config.isLoading || tools.isLoading || conversations.isLoading
  if (loading || !apiKey || dismissed) return null

  const steps: Step[] = [
    {
      label: 'Upload policy documents',
      description: 'Add at least one source so the agent has something to cite.',
      done: (documents.data?.length ?? 0) > 0,
      to: '/knowledge-base',
      cta: 'Upload',
    },
    {
      label: 'Set the agent config',
      description: 'Publish a config version so the agent has rules to follow.',
      done: Boolean(config.data?.activated_at),
      to: '/config',
      cta: 'Configure',
    },
    {
      label: 'Import tools',
      description: 'Import an OpenAPI spec so the agent can take real actions.',
      done: (tools.data?.length ?? 0) > 0,
      to: '/tools',
      cta: 'Import',
    },
    {
      label: 'Test in the playground',
      // PENDING: no dedicated "tested" signal in the contract -- any
      // conversation existing is the closest real proxy available.
      description: 'Send a message as a customer to see the agent respond.',
      done: (conversations.data?.length ?? 0) > 0,
      to: '/playground',
      cta: 'Open playground',
    },
    {
      label: 'Install the widget',
      // PENDING: no backend "widget seen on a real page" signal either
      // -- this is a manual acknowledgement, not a detected event.
      description: 'Embed the widget snippet on your site, then confirm it below.',
      done: widgetAck,
      to: '/api-keys',
      cta: 'Get the widget key',
    },
  ]

  const doneCount = steps.filter((s) => s.done).length
  if (doneCount === steps.length) return null

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-4">
        <div>
          <CardTitle>Get set up</CardTitle>
          <p className="text-muted-foreground mt-1 text-sm">{doneCount} of {steps.length} steps complete</p>
        </div>
        <Button variant="ghost" size="icon" aria-label="Hide setup checklist" onClick={() => { window.localStorage.setItem(dismissedKeyFor(apiKey), 'true'); setDismissed(true) }}>
          <XIcon className="size-4" aria-hidden="true" />
        </Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <Progress
          value={(doneCount / steps.length) * 100}
          aria-label="Setup progress"
          aria-valuetext={`${doneCount} of ${steps.length} steps complete`}
        />
        <ol className="flex flex-col divide-y">
          {steps.map((step) => (
            <li key={step.label} className="flex items-center justify-between gap-4 py-3">
              <div className="flex items-center gap-3">
                <span
                  className={cn(
                    'flex size-6 shrink-0 items-center justify-center rounded-full border text-xs',
                    step.done ? 'bg-status-ready/15 border-status-ready/30 text-status-ready' : 'text-muted-foreground',
                  )}
                >
                  {step.done && <CheckIcon className="size-3.5" aria-hidden="true" />}
                </span>
                <div>
                  <p className={cn('text-sm font-medium', step.done && 'text-muted-foreground line-through')}>{step.label}</p>
                  <p className="text-muted-foreground text-xs">{step.description}</p>
                </div>
              </div>
              {step.done ? (
                <Badge variant="outline">Done</Badge>
              ) : step.label === 'Install the widget' ? (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    window.localStorage.setItem(widgetInstalledKeyFor(apiKey), 'true')
                    setWidgetAck(true)
                  }}
                >
                  I've installed it
                </Button>
              ) : (
                <Button size="sm" variant="outline" asChild>
                  <Link to={step.to}>{step.cta}</Link>
                </Button>
              )}
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  )
}
