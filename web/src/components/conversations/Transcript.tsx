import { cn } from '@/lib/utils'
import { ActionCallCard } from '@/components/chat/ActionCallCard'
import { CitationChip } from '@/components/chat/CitationChip'

import type { ConversationMessage } from '@/api/pending'

const ROLE_LABEL: Record<ConversationMessage['role'], string> = {
  customer: 'Customer',
  bot: 'Bot',
  agent: 'Agent',
}

export function Transcript({ messages }: { messages: ConversationMessage[] }) {
  return (
    <ol className="flex flex-col gap-4">
      {messages.map((message) => (
        <li
          key={message.id}
          className={cn(
            'flex flex-col gap-2 rounded-lg border p-3',
            message.role === 'customer' ? 'bg-background' : 'bg-accent/30',
          )}
        >
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium">{ROLE_LABEL[message.role]}</span>
            <time dateTime={message.created_at} className="text-muted-foreground">
              {new Date(message.created_at).toLocaleString()}
            </time>
          </div>
          <p className="text-sm whitespace-pre-wrap">{message.content}</p>
          {message.citations.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {message.citations.map((citation) => (
                <CitationChip key={citation.chunk_id} citation={citation} />
              ))}
            </div>
          )}
          {message.actions.length > 0 && (
            <div className="flex flex-col gap-1.5">
              {message.actions.map((action) => (
                <ActionCallCard key={action.id} action={action} />
              ))}
            </div>
          )}
        </li>
      ))}
    </ol>
  )
}
