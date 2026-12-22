import { cn } from '@/lib/utils'
import { ActionCallCard } from '@/components/chat/ActionCallCard'
import { CitationChip } from '@/components/chat/CitationChip'
import { StepTimeline } from '@/components/chat/StepTimeline'
import { formatRelativeTime } from '@/lib/format'

import type { ConversationMessage, MessageRole } from '@/api/pending'

const ROLE_LABEL: Record<MessageRole, string> = {
  user: 'Customer',
  assistant: 'Bot',
  human_agent: 'Agent',
  system: 'System',
}

export function Transcript({ messages }: { messages: ConversationMessage[] }) {
  return (
    <ol className="flex flex-col gap-4">
      {messages.map((message) => (
        <li
          key={message.id}
          className={cn(
            'flex flex-col gap-2 rounded-lg border p-3',
            message.role === 'user' ? 'bg-background' : 'bg-accent/30',
          )}
        >
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium">{ROLE_LABEL[message.role]}</span>
            <time
              dateTime={message.created_at}
              title={new Date(message.created_at).toLocaleString()}
              className="text-muted-foreground"
            >
              {formatRelativeTime(message.created_at)}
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
              {message.actions.map((action, i) => (
                <ActionCallCard key={i} action={action} />
              ))}
            </div>
          )}
          {message.role === 'assistant' && <StepTimeline steps={message.steps} />}
        </li>
      ))}
    </ol>
  )
}
