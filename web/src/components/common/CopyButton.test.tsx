import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { CopyButton } from '@/components/common/CopyButton'

describe('CopyButton', () => {
  it('copies the given value and shows a confirmation', async () => {
    // user-event's own setup() installs its own navigator.clipboard stub
    // for copy/paste support, so stub writeText *after* setup() (stubbing
    // it earlier gets overwritten) and read it back off the clipboard
    // object user-event wired up, not the module-local variable.
    const user = userEvent.setup()
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator.clipboard, 'writeText', { value: writeText, configurable: true })

    render(<CopyButton value="sd_live_super_secret" />)

    await user.click(screen.getByRole('button', { name: /copy/i }))

    expect(writeText).toHaveBeenCalledWith('sd_live_super_secret')
    expect(await screen.findByText(/copied/i)).toBeInTheDocument()
  })
})
