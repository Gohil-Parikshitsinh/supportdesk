import { screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { setStoredApiKey } from '@/api/client'
import { EvalPage } from '@/pages/EvalPage'
import { renderWithProviders } from '@/test/renderWithProviders'

const KAPDA_ADMIN_KEY = 'sd_live_demo_kapda_co_0000000000'

// W4C-002 (item 18, Wave 4 Codex finding PR #7): the "Platform" scope
// option always failed for tenant admins -- there is no platform
// sign-in flow anywhere in the dashboard for them to actually use it.
describe('EvalPage scope selector', () => {
  beforeEach(() => {
    setStoredApiKey(KAPDA_ADMIN_KEY)
  })
  afterEach(() => {
    setStoredApiKey(null)
  })

  it('never offers a "Platform" scope option for a tenant admin (no platform sign-in exists)', async () => {
    renderWithProviders(<EvalPage />, { route: '/eval' })

    await waitFor(() => expect(screen.getByText(/your tenant's results/i)).toBeInTheDocument())

    expect(screen.queryByRole('button', { name: /^platform$/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('group', { name: /scope/i })).not.toBeInTheDocument()
  })

  it("always shows the tenant's own results, never the platform-aggregated run", async () => {
    renderWithProviders(<EvalPage />, { route: '/eval' })

    // The mocked platform-scope run uses a different `run_id` suffix
    // (`-platform`) and 3x the case count -- if scope ever silently
    // becomes 'platform' despite there being no selector, this would
    // show the platform run instead.
    await waitFor(() => expect(screen.getByText('eval-2026-12-21-001')).toBeInTheDocument())
    expect(screen.queryByText('eval-2026-12-21-platform')).not.toBeInTheDocument()
  })
})
