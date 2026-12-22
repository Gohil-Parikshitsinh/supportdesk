import { FileTextIcon } from 'lucide-react'

import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

import type { Citation } from '@/api/pending'

export function CitationChip({ citation }: { citation: Citation }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className="bg-accent text-accent-foreground inline-flex cursor-default items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-medium">
          <FileTextIcon className="size-3" aria-hidden="true" />
          {citation.citation_label}
        </span>
      </TooltipTrigger>
      <TooltipContent>
        {citation.section ?? 'Document'}
        {citation.page ? `, p. ${citation.page}` : ''}
      </TooltipContent>
    </Tooltip>
  )
}
