import { SendIcon } from 'lucide-react'
import * as React from 'react'

import { ActionCallCard } from '@/components/chat/ActionCallCard'
import { CitationChip } from '@/components/chat/CitationChip'
import { StepTimeline } from '@/components/chat/StepTimeline'
import { PageHeader } from '@/components/common/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { useChatSocket } from '@/hooks/useChatSocket'

export function PlaygroundPage() {
  const { status, messages, handoff, sendMessage } = useChatSocket()
  const [draft, setDraft] = React.useState('')
  const listRef = React.useRef<HTMLDivElement>(null)

  React.useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight })
  }, [messages])

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!draft.trim()) return
    sendMessage(draft)
    setDraft('')
  }

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Chat playground"
        description="Chat as a customer and watch every step the agent takes -- citations and verdicts included."
      />

      <Card className="flex h-[32rem] flex-col">
        <div className="flex items-center justify-between border-b px-4 py-2 text-xs">
          <span className="text-muted-foreground">
            {status === 'connecting' && 'Connecting...'}
            {status === 'open' && 'Connected'}
            {status === 'closed' && 'Disconnected'}
          </span>
          {handoff && <Badge variant="destructive">Handed off to a human</Badge>}
        </div>

        <CardContent ref={listRef} className="flex-1 space-y-3 overflow-y-auto py-4">
          {messages.length === 0 && (
            <p className="text-muted-foreground text-center text-sm">Say hello to start.</p>
          )}
          {messages.map((message) => (
            <div
              key={message.id}
              className={cn('flex flex-col gap-2 rounded-lg border p-3 text-sm', message.role === 'user' ? 'ml-auto max-w-[80%] bg-accent/30' : 'mr-auto max-w-[80%]')}
            >
              <p className="whitespace-pre-wrap">
                {message.content}
                {message.streaming && <span className="animate-pulse">...</span>}
              </p>
              {message.citations.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {message.citations.map((citation) => (
                    <CitationChip key={citation.chunk_id} citation={citation} />
                  ))}
                </div>
              )}
              {message.actions.map((action, i) => (
                <ActionCallCard key={i} action={action} />
              ))}
              {message.role === 'assistant' && <StepTimeline steps={message.steps} />}
            </div>
          ))}
        </CardContent>

        <form onSubmit={handleSubmit} className="flex gap-2 border-t p-3">
          <Input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Type a message..."
            aria-label="Message"
            disabled={status !== 'open'}
          />
          <Button type="submit" disabled={status !== 'open' || !draft.trim()} aria-label="Send message">
            <SendIcon />
          </Button>
        </form>
      </Card>
    </div>
  )
}
