import { CheckIcon, CopyIcon } from 'lucide-react'
import * as React from 'react'

import { Button } from '@/components/ui/button'

export function CopyButton({ value, label = 'Copy' }: { value: string; label?: string }) {
  const [copied, setCopied] = React.useState(false)

  async function handleCopy() {
    await navigator.clipboard.writeText(value)
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1_500)
  }

  return (
    <Button type="button" variant="outline" size="sm" onClick={handleCopy} aria-label={copied ? 'Copied' : label}>
      {copied ? <CheckIcon className="text-success" /> : <CopyIcon />}
      {copied ? 'Copied' : label}
    </Button>
  )
}
