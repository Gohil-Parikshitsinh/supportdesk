import { FileUpIcon, SearchIcon, Trash2Icon, UploadCloudIcon } from 'lucide-react'
import * as React from 'react'
import { toast } from 'sonner'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { PageHeader } from '@/components/common/PageHeader'
import { DocumentStatusBadge } from '@/components/common/StatusBadge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useDeleteDocument, useDocuments, useUploadDocument } from '@/hooks/useDocuments'
import { useRetrievalSearch } from '@/hooks/useRetrievalSearch'

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function DropZone({ onFiles }: { onFiles: (files: FileList) => void }) {
  const [dragging, setDragging] = React.useState(false)
  const inputRef = React.useRef<HTMLInputElement>(null)

  return (
    // The hidden file input is a *sibling* of the clickable role="button"
    // area, not a descendant -- axe's `nested-interactive` check (focusable
    // controls must not nest) correctly flags an <input> nested inside a
    // role="button" element, since that confuses assistive tech about
    // which element is actually interactive.
    <div>
      <div
        role="button"
        tabIndex={0}
        aria-label="Upload documents: drag and drop or press Enter to browse"
        onClick={() => inputRef.current?.click()}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') inputRef.current?.click()
        }}
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragging(false)
          if (e.dataTransfer.files.length > 0) onFiles(e.dataTransfer.files)
        }}
        className={`flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed p-8 text-center transition-colors ${
          dragging ? 'border-primary bg-accent/40' : 'hover:bg-accent/20'
        }`}
      >
        <UploadCloudIcon className="text-muted-foreground size-8" aria-hidden="true" />
        <p className="text-sm font-medium">Drop a file here, or click to browse</p>
        <p className="text-muted-foreground text-xs">PDF, DOCX, TXT -- up to 20 MB</p>
      </div>
      <input
        ref={inputRef}
        type="file"
        className="sr-only"
        aria-hidden="true"
        tabIndex={-1}
        onChange={(e) => e.target.files && onFiles(e.target.files)}
      />
    </div>
  )
}

function DocumentsSection() {
  const documents = useDocuments()
  const upload = useUploadDocument()
  const deleteDocument = useDeleteDocument()
  const [pendingDelete, setPendingDelete] = React.useState<string | null>(null)

  function handleFiles(files: FileList) {
    Array.from(files).forEach((file) => {
      upload.mutate(file, {
        onSuccess: () => toast.success(`${file.name} uploaded -- processing...`),
        onError: () => toast.error(`Failed to upload ${file.name}`),
      })
    })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Documents</CardTitle>
        <CardDescription>Policy documents, FAQs, and guides the agent can cite from.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <DropZone onFiles={handleFiles} />

        {documents.isLoading && (
          <div className="flex flex-col gap-2">
            {Array.from({ length: 3 }, (_, i) => (
              <Skeleton key={i} className="h-10" />
            ))}
          </div>
        )}

        {documents.isError && <ErrorState message="Couldn't load documents." onRetry={() => void documents.refetch()} />}

        {documents.data && documents.data.length === 0 && (
          <EmptyState icon={FileUpIcon} title="No documents yet" description="Drop one above to start building your knowledge base." />
        )}

        {documents.data && documents.data.length > 0 && (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Filename</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Pages</TableHead>
                <TableHead>Chunks</TableHead>
                <TableHead>Size</TableHead>
                <TableHead aria-label="Actions" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {documents.data.map((doc) => (
                <TableRow key={doc.id}>
                  <TableCell className="max-w-64 truncate font-medium" title={doc.filename}>
                    {doc.filename}
                  </TableCell>
                  <TableCell>
                    <DocumentStatusBadge status={doc.status} />
                    {doc.status === 'failed' && doc.error && (
                      <p className="text-destructive mt-1 max-w-56 text-xs text-wrap">{doc.error}</p>
                    )}
                  </TableCell>
                  <TableCell>{doc.pages ?? '--'}</TableCell>
                  <TableCell>{doc.chunk_count ?? '--'}</TableCell>
                  <TableCell>{formatBytes(doc.size_bytes)}</TableCell>
                  <TableCell>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={`Delete ${doc.filename}`}
                      onClick={() => setPendingDelete(doc.id)}
                    >
                      <Trash2Icon className="text-destructive" />
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>

      <ConfirmDialog
        open={pendingDelete !== null}
        onOpenChange={(open) => !open && setPendingDelete(null)}
        title="Delete document?"
        description="This removes it from the knowledge base. The agent will no longer be able to cite it. This can't be undone."
        confirmLabel="Delete"
        destructive
        onConfirm={async () => {
          if (!pendingDelete) return
          await deleteDocument.mutateAsync(pendingDelete)
          toast.success('Document deleted')
        }}
      />
    </Card>
  )
}

function SearchPlayground() {
  const [query, setQuery] = React.useState('')
  const search = useRetrievalSearch()

  function handleSearch(e: React.FormEvent) {
    e.preventDefault()
    if (!query.trim()) return
    search.mutate({ query, top_k: 8 })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Search playground</CardTitle>
        <CardDescription>Try a retrieval query and inspect ranking and citation labels.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <form onSubmit={handleSearch} className="flex gap-2">
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="e.g. what is the refund window for damaged items?"
            aria-label="Search query"
          />
          <Button type="submit" disabled={search.isPending}>
            <SearchIcon />
            {search.isPending ? 'Searching...' : 'Search'}
          </Button>
        </form>

        {search.isError && <ErrorState message="Search failed." />}

        {search.data && search.data.results.length === 0 && (
          <EmptyState icon={SearchIcon} title="No results" description="Try a different query, or make sure documents have finished processing." />
        )}

        {search.data && search.data.results.length > 0 && (
          <ol className="flex flex-col gap-3">
            {search.data.results.map((result) => (
              <li key={result.chunk_id} className="rounded-lg border p-3">
                <div className="mb-1 flex flex-wrap items-center gap-2 text-xs">
                  <span className="bg-accent text-accent-foreground rounded-md px-1.5 py-0.5 font-medium">
                    {result.citation_label}
                  </span>
                  <span className="text-muted-foreground">{result.filename}</span>
                  {result.section && <span className="text-muted-foreground">&middot; {result.section}</span>}
                  {result.page && <span className="text-muted-foreground">&middot; p. {result.page}</span>}
                </div>
                <p className="text-sm">{result.content}</p>
                <dl className="text-muted-foreground mt-2 flex flex-wrap gap-x-4 gap-y-1 font-mono text-xs">
                  <div>
                    <dt className="inline">lexical_rank: </dt>
                    <dd className="inline">{result.lexical_rank ?? '--'}</dd>
                  </div>
                  <div>
                    <dt className="inline">vector_rank: </dt>
                    <dd className="inline">{result.vector_rank ?? '--'}</dd>
                  </div>
                  <div>
                    <dt className="inline">rrf_score: </dt>
                    <dd className="inline">{result.rrf_score.toFixed(4)}</dd>
                  </div>
                  <div>
                    <dt className="inline">rerank_score: </dt>
                    <dd className="inline">{result.rerank_score?.toFixed(3) ?? '--'}</dd>
                  </div>
                </dl>
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  )
}

export function KnowledgeBasePage() {
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Knowledge base" description="Documents the agent uses to answer with citations." />
      <DocumentsSection />
      <SearchPlayground />
    </div>
  )
}
