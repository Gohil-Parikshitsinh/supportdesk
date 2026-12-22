import { render, screen, fireEvent } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { CommandPalette, openCommandPalette } from '@/components/common/CommandPalette'

function renderPalette() {
  return render(
    <MemoryRouter>
      <CommandPalette />
    </MemoryRouter>,
  )
}

describe('CommandPalette', () => {
  it('opens with Cmd+K and lists every nav screen', async () => {
    renderPalette()
    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(screen.getByRole('option', { name: /overview/i })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: /handoff inbox/i })).toBeInTheDocument()
  })

  it('opens via the exposed openCommandPalette() escape hatch', async () => {
    renderPalette()
    openCommandPalette()
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('filters the list as you type', async () => {
    const user = userEvent.setup()
    renderPalette()
    openCommandPalette()
    const input = await screen.findByPlaceholderText('Jump to...')
    await user.type(input, 'eval')
    expect(screen.getByRole('option', { name: /eval results/i })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: /^overview$/i })).not.toBeInTheDocument()
  })
})
