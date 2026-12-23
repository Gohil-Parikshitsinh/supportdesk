import { AlertCircleIcon, AlertTriangleIcon, CheckCircle2Icon } from 'lucide-react'
import * as React from 'react'
import { toast } from 'sonner'

import { ErrorState } from '@/components/common/ErrorState'
import { PageHeader } from '@/components/common/PageHeader'
import { ConfigEditor } from '@/components/config/ConfigEditor'
import { VersionDiffDialog } from '@/components/config/VersionDiffDialog'
import { VersionList } from '@/components/config/VersionList'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import {
  useActivateConfigVersion,
  useActiveConfig,
  useConfigVersions,
  useSaveConfig,
  useValidateConfig,
} from '@/hooks/useConfig'

import type { ConfigVersion } from '@/api/pending'

const STARTER_YAML = `tenant: your-tenant
tone: friendly, concise
refund:
  max_amount_usd: 0
  requires_receipt: true
escalation:
  on_negative_sentiment: true
permitted_actions: []
`

export function ConfigPage() {
  const active = useActiveConfig()
  const versions = useConfigVersions()
  const validate = useValidateConfig()
  const save = useSaveConfig()
  const activate = useActivateConfigVersion()

  const [yamlText, setYamlText] = React.useState<string | null>(null)
  const [note, setNote] = React.useState('')
  const [diffTarget, setDiffTarget] = React.useState<ConfigVersion | null>(null)
  const [activateTarget, setActivateTarget] = React.useState<ConfigVersion | null>(null)

  React.useEffect(() => {
    if (active.data && yamlText === null) setYamlText(active.data.yaml_text)
  }, [active.data, yamlText])

  // Debounce validation ~500ms after typing stops (see Tool Guidelines /
  // Example in the Phase 3 prompt).
  React.useEffect(() => {
    if (yamlText === null) return
    const handle = window.setTimeout(() => {
      validate.mutate(yamlText)
    }, 500)
    return () => window.clearTimeout(handle)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [yamlText])

  const dirty = active.data && yamlText !== null && yamlText !== active.data.yaml_text

  async function handleSave() {
    if (yamlText === null) return
    await save.mutateAsync({ yaml_text: yamlText, note: note || undefined })
    setNote('')
    toast.success('Saved as a new version')
  }

  if (active.isLoading || yamlText === null) {
    if (active.isError && active.error instanceof Error && !active.data) {
      return (
        <div className="flex flex-col gap-6">
          <PageHeader title="Agent config" />
          <Card>
            <CardContent className="py-6">
              <p className="text-muted-foreground mb-4 text-sm">
                No config yet for this tenant -- start from a template.
              </p>
              <Button onClick={() => setYamlText(STARTER_YAML)}>Start from template</Button>
            </CardContent>
          </Card>
        </div>
      )
    }
    return (
      <div className="flex flex-col gap-6">
        <PageHeader title="Agent config" />
        <Skeleton className="h-96" />
      </div>
    )
  }

  if (!active.data) return null // unreachable: guarded above, but narrows active.data for TS below

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[2fr_1fr]">
      <div className="flex flex-col gap-4">
        <PageHeader
          title="Agent config"
          description="Tone, refund limits, escalation rules and permitted actions, as YAML."
          actions={
            <Button onClick={handleSave} disabled={!dirty || save.isPending}>
              {save.isPending ? 'Saving...' : 'Save as new version'}
            </Button>
          }
        />

        <Card>
          <CardContent className="flex flex-col gap-3 pt-6">
            <ConfigEditor
              value={yamlText}
              onChange={setYamlText}
              errors={validate.data?.errors ?? []}
              warnings={validate.data?.warnings ?? []}
            />

            <div className="flex items-center gap-2 text-sm">
              {validate.isPending && <span className="text-muted-foreground">Validating...</span>}
              {validate.data?.valid && (
                <span className="text-status-ready flex items-center gap-1.5">
                  <CheckCircle2Icon className="size-4" /> Valid
                </span>
              )}
              {validate.data && !validate.data.valid && (
                <span className="text-destructive flex items-center gap-1.5">
                  <AlertCircleIcon className="size-4" />
                  {validate.data.errors.length} error{validate.data.errors.length === 1 ? '' : 's'}
                </span>
              )}
              {validate.data && validate.data.warnings.length > 0 && (
                <span className="text-status-processing flex items-center gap-1.5">
                  <AlertTriangleIcon className="size-4" />
                  {validate.data.warnings.length} warning{validate.data.warnings.length === 1 ? '' : 's'}
                </span>
              )}
            </div>

            {validate.data && validate.data.errors.length > 0 && (
              <ul className="text-destructive flex flex-col gap-1 text-xs">
                {validate.data.errors.map((e, i) => (
                  <li key={i}>
                    Line {e.line}: {e.message}
                  </li>
                ))}
              </ul>
            )}

            <Input
              placeholder="Optional note for this version (e.g. 'raised refund limit')"
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          </CardContent>
        </Card>
      </div>

      <div className="flex flex-col gap-4">
        <Card>
          <CardHeader>
            <CardTitle>Version history</CardTitle>
            <CardDescription>Every saved version; activate to make it live.</CardDescription>
          </CardHeader>
          <CardContent>
            {versions.isLoading && <Skeleton className="h-32" />}
            {versions.isError && <ErrorState message="Couldn't load versions." onRetry={() => void versions.refetch()} />}
            {versions.data && (
              <VersionList
                versions={versions.data}
                activeVersion={active.data?.version}
                onView={setDiffTarget}
                onActivate={setActivateTarget}
              />
            )}
          </CardContent>
        </Card>
      </div>

      {diffTarget && (
        <VersionDiffDialog
          open={Boolean(diffTarget)}
          onOpenChange={(open) => !open && setDiffTarget(null)}
          fromLabel={`active (v${active.data.version})`}
          toLabel={`v${diffTarget.version}`}
          fromText={active.data.yaml_text}
          toText={diffTarget.yaml_text}
        />
      )}

      {activateTarget && (
        <VersionDiffDialog
          open={Boolean(activateTarget)}
          onOpenChange={(open) => !open && setActivateTarget(null)}
          fromLabel={`active (v${active.data.version})`}
          toLabel={`v${activateTarget.version}`}
          fromText={active.data.yaml_text}
          toText={activateTarget.yaml_text}
          confirmLabel="Activate"
          onConfirm={() => {
            activate.mutate(activateTarget.version, {
              onSuccess: () => toast.success(`v${activateTarget.version} is now active`),
            })
          }}
        />
      )}
    </div>
  )
}
