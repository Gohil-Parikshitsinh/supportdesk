import { CodeIcon, KeyRoundIcon, UploadIcon, WrenchIcon } from 'lucide-react'
import * as React from 'react'
import { toast } from 'sonner'

import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { PageHeader } from '@/components/common/PageHeader'
import { SchemaViewerDialog } from '@/components/tools/SchemaViewerDialog'
import { SetSecretDialog } from '@/components/tools/SetSecretDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { useImportTools, usePatchTool, useSetToolSecret, useTools } from '@/hooks/useTools'

import type { ToolSummary } from '@/api/pending'

function ImportPanel() {
  const [specText, setSpecText] = React.useState('')
  const [url, setUrl] = React.useState('')
  const importTools = useImportTools()

  function handleImport(e: React.FormEvent) {
    e.preventDefault()
    importTools.mutate(
      specText ? { spec_text: specText } : { url },
      {
        onSuccess: (report) => {
          const total = report.added.length + report.changed.length
          toast.success(total > 0 ? `Imported ${total} tool${total === 1 ? '' : 's'}` : 'Import finished, nothing new')
        },
        onError: () => toast.error('Import failed'),
      },
    )
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Import tools</CardTitle>
        <CardDescription>From a URL to an OpenAPI spec, or paste one directly.</CardDescription>
      </CardHeader>
      <CardContent>
        <Tabs defaultValue="url">
          <TabsList>
            <TabsTrigger value="url">From URL</TabsTrigger>
            <TabsTrigger value="paste">Paste spec</TabsTrigger>
          </TabsList>
          <form onSubmit={handleImport} className="mt-3 flex flex-col gap-3">
            <TabsContent value="url">
              <Label htmlFor="tool-url" className="sr-only">
                Spec URL
              </Label>
              <Input
                id="tool-url"
                placeholder="https://api.example.com/openapi.json"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
              />
            </TabsContent>
            <TabsContent value="paste">
              <Label htmlFor="tool-spec" className="sr-only">
                Spec text
              </Label>
              <Textarea
                id="tool-spec"
                rows={6}
                className="font-mono text-xs"
                placeholder="paste OpenAPI YAML or JSON..."
                value={specText}
                onChange={(e) => setSpecText(e.target.value)}
              />
            </TabsContent>
            <Button type="submit" className="self-start" disabled={importTools.isPending || (!url && !specText)}>
              <UploadIcon />
              {importTools.isPending ? 'Importing...' : 'Import'}
            </Button>
          </form>
        </Tabs>

        {importTools.data && (
          <div className="mt-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
            <ReportStat label="Added" count={importTools.data.added.length} />
            <ReportStat label="Changed" count={importTools.data.changed.length} />
            <ReportStat label="Removed" count={importTools.data.removed.length} />
            <ReportStat label="Skipped" count={importTools.data.skipped.length} />
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function ReportStat({ label, count }: { label: string; count: number }) {
  return (
    <div className="rounded-md border p-2 text-center">
      <p className="text-lg font-semibold tabular-nums">{count}</p>
      <p className="text-muted-foreground text-xs">{label}</p>
    </div>
  )
}

function ToolRow({ tool }: { tool: ToolSummary }) {
  const patchTool = usePatchTool()
  const setSecret = useSetToolSecret()
  const [editingDescription, setEditingDescription] = React.useState(false)
  const [description, setDescription] = React.useState(tool.description)
  const [schemaOpen, setSchemaOpen] = React.useState(false)
  const [secretOpen, setSecretOpen] = React.useState(false)

  return (
    <TableRow>
      <TableCell className="font-mono font-medium">{tool.name}</TableCell>
      <TableCell>
        <Badge variant="outline" className="font-mono">
          {tool.method}
        </Badge>
      </TableCell>
      <TableCell className="max-w-72">
        {editingDescription ? (
          <form
            className="flex gap-1"
            onSubmit={(e) => {
              e.preventDefault()
              patchTool.mutate(
                { id: tool.id, patch: { description } },
                { onSuccess: () => setEditingDescription(false) },
              )
            }}
          >
            <Input value={description} onChange={(e) => setDescription(e.target.value)} className="h-8" />
            <Button type="submit" size="sm">
              Save
            </Button>
          </form>
        ) : (
          <button
            type="button"
            className="block w-full truncate text-left text-sm hover:underline"
            onClick={() => setEditingDescription(true)}
            title={tool.description}
          >
            {tool.description}
          </button>
        )}
      </TableCell>
      <TableCell>
        <Switch
          checked={tool.enabled}
          aria-label={`${tool.enabled ? 'Disable' : 'Enable'} ${tool.name}`}
          onCheckedChange={(checked) => patchTool.mutate({ id: tool.id, patch: { enabled: checked } })}
        />
      </TableCell>
      <TableCell>
        {tool.has_secret ? (
          <span className="text-muted-foreground text-xs">
            Set {tool.secret_set_at ? new Date(tool.secret_set_at).toLocaleDateString() : ''}
          </span>
        ) : (
          <span className="text-muted-foreground text-xs">Not set</span>
        )}
      </TableCell>
      <TableCell>
        <div className="flex gap-1">
          <Button variant="ghost" size="icon" aria-label={`View schema for ${tool.name}`} onClick={() => setSchemaOpen(true)}>
            <CodeIcon />
          </Button>
          <Button variant="ghost" size="icon" aria-label={`Set secret for ${tool.name}`} onClick={() => setSecretOpen(true)}>
            <KeyRoundIcon />
          </Button>
        </div>
      </TableCell>

      <SchemaViewerDialog open={schemaOpen} onOpenChange={setSchemaOpen} toolName={tool.name} schema={tool.parameters_schema} />
      <SetSecretDialog
        open={secretOpen}
        onOpenChange={setSecretOpen}
        toolName={tool.name}
        submitting={setSecret.isPending}
        onSubmit={(value) =>
          setSecret.mutate(
            { id: tool.id, value },
            {
              onSuccess: () => {
                toast.success('Secret saved')
                setSecretOpen(false)
              },
            },
          )
        }
      />
    </TableRow>
  )
}

export function ToolsPage() {
  const tools = useTools()

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Tools" description="APIs the agent is allowed to call, under the policy validator." />
      <ImportPanel />

      <Card>
        <CardHeader>
          <CardTitle>Configured tools</CardTitle>
        </CardHeader>
        <CardContent>
          {tools.isLoading && <Skeleton className="h-40" />}
          {tools.isError && <ErrorState message="Couldn't load tools." onRetry={() => void tools.refetch()} />}
          {tools.data && tools.data.length === 0 && (
            <EmptyState icon={WrenchIcon} title="No tools yet" description="Import an OpenAPI spec above to add some." />
          )}
          {tools.data && tools.data.length > 0 && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Name</TableHead>
                  <TableHead>Method</TableHead>
                  <TableHead>Description</TableHead>
                  <TableHead>Enabled</TableHead>
                  <TableHead>Secret</TableHead>
                  <TableHead aria-label="Actions" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {tools.data.map((tool) => (
                  <ToolRow key={tool.id} tool={tool} />
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
