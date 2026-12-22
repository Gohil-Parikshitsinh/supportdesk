import {
  BookOpenCheckIcon,
  LockIcon,
  MessagesSquareIcon,
  ShieldCheckIcon,
  SlidersHorizontalIcon,
  UsersIcon,
} from 'lucide-react'
import * as React from 'react'
import { Link, Navigate } from 'react-router-dom'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { useAuth } from '@/hooks/useAuth'
import { useTheme } from '@/hooks/useTheme'
import { DEMO_TENANTS } from '@/lib/demoTenants'

const HOW_IT_WORKS = [
  {
    title: 'Upload policies',
    description: 'Drop in your refund policy, FAQs or terms -- SupportDesk chunks, embeds and indexes them for retrieval.',
    icon: BookOpenCheckIcon,
  },
  {
    title: 'Set the rules',
    description: 'Write what the agent may do and when it must stop in a plain YAML config -- refund limits, escalation triggers, tone.',
    icon: SlidersHorizontalIcon,
  },
  {
    title: 'Agent answers safely',
    description: 'Every reply is grounded in a cited source and every action is checked against your rules before it runs.',
    icon: ShieldCheckIcon,
  },
  {
    title: 'Humans take over',
    description: "When the agent isn't confident, or a rule requires it, a teammate picks up the same thread instantly.",
    icon: UsersIcon,
  },
] as const

const SAFETY_STORY = [
  {
    title: 'Policy validator',
    description: 'Every tool call is checked against your YAML rules before it executes -- limits, required approvals, keywords.',
    icon: ShieldCheckIcon,
  },
  {
    title: 'Guardrails',
    description: 'Prompt-injection and jailbreak attempts are detected and blocked before they reach a tool or a customer.',
    icon: LockIcon,
  },
  {
    title: 'Tenant isolation',
    description: "Every tenant's documents, config and conversations are isolated at the database level -- no cross-tenant leakage.",
    icon: UsersIcon,
  },
] as const

export function LandingPage() {
  const { apiKey, signIn } = useAuth()
  const { theme } = useTheme()
  const [open, setOpen] = React.useState(false)

  if (apiKey) return <Navigate to="/overview" replace />

  return (
    <div className="bg-background min-h-screen">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
        <div className="flex items-center gap-2 font-semibold tracking-tight">
          <MessagesSquareIcon className="text-primary size-5" aria-hidden="true" />
          SupportDesk
        </div>
        <div className="flex items-center gap-2">
          <Button variant="ghost" asChild>
            <Link to="/sign-in">Sign in</Link>
          </Button>
          <Button onClick={() => setOpen((v) => !v)}>Try the demo</Button>
        </div>
      </header>

      {open && (
        <div className="border-b">
          <div className="mx-auto max-w-6xl px-6 py-4">
            <p className="text-muted-foreground mb-3 text-sm">
              Pick a demo tenant -- every one is a sandboxed, read-only-in-spirit workspace with seed data (see note below).
            </p>
            <div className="grid gap-3 sm:grid-cols-3">
              {DEMO_TENANTS.map((tenant) => (
                <button
                  key={tenant.slug}
                  type="button"
                  onClick={() => signIn(tenant.adminKey)}
                  className="hover:border-primary hover:bg-accent/40 focus-visible:ring-ring rounded-lg border p-4 text-left transition-colors focus-visible:ring-2 focus-visible:outline-none"
                >
                  <p className="font-medium">{tenant.name}</p>
                  <p className="text-muted-foreground mt-1 text-sm">{tenant.blurb}</p>
                </button>
              ))}
            </div>
            <p className="text-muted-foreground mt-3 text-xs">
              Demo mode -- sandboxed seed data, reset on reload. PENDING (backend): a true read-only demo API-key
              scope; see the PR description.
            </p>
          </div>
        </div>
      )}

      <main className="mx-auto max-w-6xl px-6 py-16">
        <section className="grid items-center gap-10 lg:grid-cols-2">
          <div>
            <Badge variant="outline" className="mb-4">
              AI customer support, with a human always one click away
            </Badge>
            <h1 className="text-4xl leading-tight font-semibold tracking-tight text-balance sm:text-5xl">
              Answers your customers trust. Rules your business controls.
            </h1>
            <p className="text-muted-foreground mt-4 max-w-md text-lg">
              SupportDesk answers with citations from your own policies, only takes actions your rules allow, and
              hands off to a teammate the moment it isn't sure -- same thread, no repeating yourself.
            </p>
            <div className="mt-6 flex gap-3">
              <Button size="lg" onClick={() => setOpen(true)}>
                Try the demo
              </Button>
              <Button size="lg" variant="outline" asChild>
                <Link to="/sign-in">Sign in with your key</Link>
              </Button>
            </div>
          </div>
          <div className="overflow-hidden rounded-xl border shadow-sm">
            <img
              src={theme === 'dark' ? '/marketing/overview-dark.png' : '/marketing/overview-light.png'}
              alt="SupportDesk overview dashboard, showing conversation volume, resolution rate and escalations over time"
              className="w-full"
              width={1440}
              height={900}
            />
          </div>
        </section>

        <section className="mt-24">
          <h2 className="text-center text-2xl font-semibold tracking-tight">How it works</h2>
          <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {HOW_IT_WORKS.map((step, i) => (
              <Card key={step.title}>
                <CardContent className="flex flex-col gap-3 py-5">
                  <div className="text-muted-foreground flex items-center justify-between">
                    <step.icon className="text-primary size-6" aria-hidden="true" />
                    <span className="text-xs font-medium tabular-nums">{String(i + 1).padStart(2, '0')}</span>
                  </div>
                  <p className="font-medium">{step.title}</p>
                  <p className="text-muted-foreground text-sm">{step.description}</p>
                </CardContent>
              </Card>
            ))}
          </div>
        </section>

        <section className="mt-24">
          <h2 className="text-center text-2xl font-semibold tracking-tight">Built to be trusted, not just fast</h2>
          <p className="text-muted-foreground mx-auto mt-2 max-w-xl text-center text-sm">
            An agent that can take real actions needs real guardrails. Here's what stands between a customer's
            message and your systems.
          </p>
          <div className="mt-8 grid gap-4 sm:grid-cols-3">
            {SAFETY_STORY.map((item) => (
              <Card key={item.title}>
                <CardContent className="flex flex-col gap-3 py-5">
                  <item.icon className="text-primary size-6" aria-hidden="true" />
                  <p className="font-medium">{item.title}</p>
                  <p className="text-muted-foreground text-sm">{item.description}</p>
                </CardContent>
              </Card>
            ))}
          </div>
        </section>

        <section className="mt-24 text-center">
          <h2 className="text-2xl font-semibold tracking-tight">See it on your own data</h2>
          <p className="text-muted-foreground mx-auto mt-2 max-w-md text-sm">
            Explore a sandboxed demo tenant, or sign in with your own admin key.
          </p>
          <Button size="lg" className="mt-6" onClick={() => setOpen(true)}>
            Try the demo
          </Button>
        </section>
      </main>

      <footer className="text-muted-foreground border-t py-8 text-center text-xs">SupportDesk -- demo build</footer>
    </div>
  )
}
