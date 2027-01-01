import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { DocumentStatusBadge, HandoffStatusBadge, VerdictBadge } from '@/components/common/StatusBadge'

describe('DocumentStatusBadge', () => {
  it.each([
    ['ready', 'ready'],
    ['processing', 'processing'],
    ['failed', 'failed'],
    ['uploaded', 'uploaded'],
  ] as const)('renders the %s status', (status, label) => {
    render(<DocumentStatusBadge status={status} />)
    expect(screen.getByTestId('document-status-badge')).toHaveTextContent(label)
  })
})

describe('HandoffStatusBadge', () => {
  it.each([
    ['open', 'Waiting'],
    ['claimed', 'Claimed'],
    ['resolved', 'Resolved'],
  ] as const)('renders the %s status as "%s"', (status, label) => {
    render(<HandoffStatusBadge status={status} />)
    expect(screen.getByTestId('handoff-status-badge')).toHaveTextContent(label)
  })
})

describe('VerdictBadge', () => {
  it.each([
    ['allow', 'allow'],
    ['deny', 'deny'],
    ['escalate', 'escalate'],
  ] as const)('renders the %s verdict', (verdict, label) => {
    render(<VerdictBadge verdict={verdict} />)
    expect(screen.getByTestId('verdict-badge')).toHaveTextContent(label)
  })
})
