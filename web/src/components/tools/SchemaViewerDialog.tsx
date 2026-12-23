import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

export function SchemaViewerDialog({
  open,
  onOpenChange,
  toolName,
  schema,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  toolName: string
  schema: Record<string, unknown>
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="font-mono">{toolName}</DialogTitle>
          <DialogDescription>Parameters JSON schema</DialogDescription>
        </DialogHeader>
        <pre className="bg-muted/40 max-h-96 overflow-auto rounded-md border p-3 font-mono text-xs">
          {JSON.stringify(schema, null, 2)}
        </pre>
      </DialogContent>
    </Dialog>
  )
}
