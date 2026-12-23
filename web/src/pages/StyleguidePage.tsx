import { ActivityIcon, AlertTriangleIcon } from 'lucide-react'
import * as React from 'react'

import { openCommandPalette } from '@/components/common/CommandPalette'
import { CopyButton } from '@/components/common/CopyButton'
import { DateRangePicker, rangeForPreset, type DateRangePreset } from '@/components/common/DateRangePicker'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { StatCard } from '@/components/common/StatCard'
import { DocumentStatusBadge, HandoffStatusBadge, VerdictBadge } from '@/components/common/StatusBadge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Progress } from '@/components/ui/progress'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { useTheme } from '@/hooks/useTheme'

import type { DocumentStatus, HandoffStatus, Verdict } from '@/api/pending'

// Explicit class strings (not interpolated) so Tailwind's static source
// scan can see and generate each one -- a template-literal `bg-${name}`
// would silently produce no CSS.
const COLOR_TOKENS = [
  { name: 'background', className: 'bg-background' },
  { name: 'foreground', className: 'bg-foreground' },
  { name: 'card', className: 'bg-card' },
  { name: 'popover', className: 'bg-popover' },
  { name: 'primary', className: 'bg-primary' },
  { name: 'secondary', className: 'bg-secondary' },
  { name: 'muted', className: 'bg-muted' },
  { name: 'accent', className: 'bg-accent' },
  { name: 'destructive', className: 'bg-destructive' },
  { name: 'success', className: 'bg-success' },
  { name: 'border', className: 'bg-border' },
] as const

const STATUS_TOKENS: DocumentStatus[] = ['uploaded', 'processing', 'ready', 'failed']
const VERDICT_TOKENS: Verdict[] = ['allow', 'deny', 'escalate']
const HANDOFF_STATUS_TOKENS: HandoffStatus[] = ['open', 'claimed', 'resolved']

function DateRangePickerDemo() {
  const [preset, setPreset] = React.useState<DateRangePreset>('14')
  const range = rangeForPreset(preset)
  return (
    <div className="flex flex-wrap items-center gap-3">
      <DateRangePicker value={preset} onChange={setPreset} />
      <span className="text-muted-foreground text-sm">
        {range.from} &rarr; {range.to}
      </span>
    </div>
  )
}

function ColorSwatch({ name, className }: { name: string; className: string }) {
  return (
    <div className="flex flex-col gap-1.5">
      <div className={`h-12 w-full rounded-md border ${className}`} />
      <p className="text-muted-foreground font-mono text-xs">--{name}</p>
    </div>
  )
}

export function StyleguidePage() {
  const { theme, toggleTheme } = useTheme()

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-10 p-8">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Styleguide</h1>
          <p className="text-muted-foreground text-sm">Design tokens and shared components, light and dark.</p>
        </div>
        <Button variant="outline" onClick={toggleTheme}>
          Toggle to {theme === 'dark' ? 'light' : 'dark'}
        </Button>
      </div>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Colour tokens</h2>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          {COLOR_TOKENS.map((token) => (
            <ColorSwatch key={token.name} name={token.name} className={token.className} />
          ))}
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Status colours</h2>
        <div className="flex flex-wrap gap-2">
          {STATUS_TOKENS.map((status) => (
            <DocumentStatusBadge key={status} status={status} />
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          {VERDICT_TOKENS.map((verdict) => (
            <VerdictBadge key={verdict} verdict={verdict} />
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          {HANDOFF_STATUS_TOKENS.map((status) => (
            <HandoffStatusBadge key={status} status={status} />
          ))}
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Stat card</h2>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <StatCard icon={ActivityIcon} label="Conversations" value="492" change={-0.14} goodDirection="neutral" />
          <StatCard icon={ActivityIcon} label="Escalations" value="68" change={-0.04} goodDirection="down" />
          <StatCard icon={ActivityIcon} label="Tool calls" value="1,093" change={null} goodDirection="neutral" />
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Date range picker</h2>
        <DateRangePickerDemo />
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Command palette</h2>
        <CardDescription>Jump to any screen -- Cmd/Ctrl+K anywhere in the app, or the button below.</CardDescription>
        <Button variant="outline" onClick={openCommandPalette}>
          Open command palette
        </Button>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Typography</h2>
        <div className="space-y-2">
          <p className="text-2xl font-semibold tracking-tight">Heading / Inter 24 / 600</p>
          <p className="text-base">Body / Inter 16 / 400 -- calm, dense, professional.</p>
          <p className="text-muted-foreground text-sm">Muted / Inter 14 / 400</p>
          <pre className="bg-muted/40 rounded-md border p-3 font-mono text-sm">
            tenant: kapda-co{'\n'}tone: friendly, concise{'\n'}refund:{'\n'} max_amount_usd: 150
          </pre>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Buttons</h2>
        <div className="flex flex-wrap gap-2">
          <Button>Default</Button>
          <Button variant="secondary">Secondary</Button>
          <Button variant="outline">Outline</Button>
          <Button variant="ghost">Ghost</Button>
          <Button variant="destructive">Destructive</Button>
          <Button variant="link">Link</Button>
          <Button disabled>Disabled</Button>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Badges</h2>
        <div className="flex flex-wrap gap-2">
          <Badge>Default</Badge>
          <Badge variant="secondary">Secondary</Badge>
          <Badge variant="outline">Outline</Badge>
          <Badge variant="destructive">Destructive</Badge>
          <Badge variant="success">Success</Badge>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Form controls</h2>
        <Card>
          <CardContent className="grid gap-4 pt-6 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="sg-input">Input</Label>
              <Input id="sg-input" placeholder="Placeholder text" />
            </div>
            <div className="space-y-2">
              <Label htmlFor="sg-textarea">Textarea</Label>
              <Textarea id="sg-textarea" placeholder="Multi-line input" />
            </div>
            <div className="flex items-center gap-2">
              <Switch id="sg-switch" />
              <Label htmlFor="sg-switch">Switch</Label>
            </div>
            <div className="space-y-2">
              <Label>Progress</Label>
              <Progress value={62} />
            </div>
          </CardContent>
        </Card>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Tabs</h2>
        <Tabs defaultValue="one">
          <TabsList>
            <TabsTrigger value="one">One</TabsTrigger>
            <TabsTrigger value="two">Two</TabsTrigger>
          </TabsList>
          <TabsContent value="one" className="text-muted-foreground p-2 text-sm">
            First tab content.
          </TabsContent>
          <TabsContent value="two" className="text-muted-foreground p-2 text-sm">
            Second tab content.
          </TabsContent>
        </Tabs>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Cards</h2>
        <Card>
          <CardHeader>
            <CardTitle>Card title</CardTitle>
            <CardDescription>Card description text goes here.</CardDescription>
          </CardHeader>
          <CardContent>Card content area.</CardContent>
        </Card>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">States</h2>
        <div className="grid gap-4 sm:grid-cols-3">
          <Skeleton className="h-20" />
          <EmptyState icon={AlertTriangleIcon} title="Empty state" description="Nothing here yet." />
          <ErrorState message="Something went wrong." onRetry={() => {}} />
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Copy button</h2>
        <CopyButton value="sd_live_example_key" />
      </section>
    </div>
  )
}
