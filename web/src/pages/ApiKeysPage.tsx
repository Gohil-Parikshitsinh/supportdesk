import { Trash2Icon } from 'lucide-react'
import * as React from 'react'
import { toast } from 'sonner'

import { CreateApiKeyDialog } from '@/components/apikeys/CreateApiKeyDialog'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { ErrorState } from '@/components/common/ErrorState'
import { PageHeader } from '@/components/common/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useApiKeys, useCreateApiKey, useRevokeApiKey } from '@/hooks/useApiKeys'
import { SecretOnceDialog } from '@/components/webhooks/SecretOnceDialog'

export function ApiKeysPage() {
  const apiKeys = useApiKeys()
  const createKey = useCreateApiKey()
  const revokeKey = useRevokeApiKey()
  const [newKey, setNewKey] = React.useState<string | null>(null)
  const [pendingRevoke, setPendingRevoke] = React.useState<string | null>(null)

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="API keys"
        description="Admin keys for the dashboard/backend; widget keys for the public chat widget."
        actions={
          <CreateApiKeyDialog
            submitting={createKey.isPending}
            onCreate={(name, admin) =>
              createKey.mutate(
                { name, admin },
                {
                  onSuccess: (created) => setNewKey(created.key),
                  onError: () => toast.error('Failed to create key'),
                },
              )
            }
          />
        }
      />

      <Card>
        <CardHeader>
          <CardTitle>Keys</CardTitle>
        </CardHeader>
        <CardContent>
          {apiKeys.isLoading && <Skeleton className="h-32" />}
          {apiKeys.isError && <ErrorState message="Couldn't load API keys." onRetry={() => void apiKeys.refetch()} />}
          {apiKeys.data && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Name</TableHead>
                  <TableHead>Prefix</TableHead>
                  <TableHead>Scopes</TableHead>
                  <TableHead>Created</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead aria-label="Actions" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {apiKeys.data.map((key) => (
                  <TableRow key={key.id}>
                    <TableCell className="font-medium">{key.name}</TableCell>
                    <TableCell className="font-mono text-xs">{key.key_prefix}...</TableCell>
                    <TableCell>
                      <div className="flex gap-1">
                        {key.scopes.map((scope) => (
                          <Badge key={scope} variant="outline">
                            {scope}
                          </Badge>
                        ))}
                      </div>
                    </TableCell>
                    <TableCell className="text-xs">{new Date(key.created_at).toLocaleDateString()}</TableCell>
                    <TableCell>
                      {key.revoked_at ? (
                        <Badge variant="destructive">Revoked</Badge>
                      ) : (
                        <Badge variant="success">Active</Badge>
                      )}
                    </TableCell>
                    <TableCell>
                      {!key.revoked_at && (
                        <Button
                          variant="ghost"
                          size="icon"
                          aria-label={`Revoke ${key.name}`}
                          onClick={() => setPendingRevoke(key.id)}
                        >
                          <Trash2Icon className="text-destructive" />
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <SecretOnceDialog secret={newKey} onClose={() => setNewKey(null)} title="API key" />

      <ConfirmDialog
        open={pendingRevoke !== null}
        onOpenChange={(open) => !open && setPendingRevoke(null)}
        title="Revoke this key?"
        description="Anything using this key will immediately lose access. This can't be undone."
        destructive
        confirmLabel="Revoke"
        onConfirm={async () => {
          if (!pendingRevoke) return
          await revokeKey.mutateAsync(pendingRevoke)
          toast.success('Key revoked')
        }}
      />
    </div>
  )
}
