import { cn } from '@/lib/utils'

import type { DocumentStatus, Verdict } from '@/api/pending'

const DOCUMENT_STATUS_STYLE: Record<DocumentStatus, string> = {
  ready: 'bg-status-ready/15 text-status-ready border-status-ready/30',
  processing: 'bg-status-processing/15 text-status-processing border-status-processing/30',
  failed: 'bg-status-failed/15 text-status-failed border-status-failed/30',
  uploaded: 'bg-status-uploaded/15 text-status-uploaded border-status-uploaded/30',
}

const VERDICT_STYLE: Record<Verdict, string> = {
  allow: 'bg-verdict-allow/15 text-verdict-allow border-verdict-allow/30',
  deny: 'bg-verdict-deny/15 text-verdict-deny border-verdict-deny/30',
  escalate: 'bg-verdict-escalate/15 text-verdict-escalate border-verdict-escalate/30',
}

export function DocumentStatusBadge({ status }: { status: DocumentStatus }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium capitalize',
        DOCUMENT_STATUS_STYLE[status],
      )}
      data-testid="document-status-badge"
    >
      <span
        className={cn(
          'size-1.5 rounded-full',
          status === 'ready' && 'bg-status-ready',
          status === 'processing' && 'bg-status-processing animate-pulse',
          status === 'failed' && 'bg-status-failed',
          status === 'uploaded' && 'bg-status-uploaded',
        )}
      />
      {status}
    </span>
  )
}

export function VerdictBadge({ verdict }: { verdict: Verdict }) {
  return (
    <span
      className={cn('inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium capitalize', VERDICT_STYLE[verdict])}
      data-testid="verdict-badge"
    >
      {verdict}
    </span>
  )
}
