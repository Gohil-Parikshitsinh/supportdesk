import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it } from 'vitest'

import { setStoredApiKey } from '@/api/client'
import { OnboardingChecklist } from '@/components/common/OnboardingChecklist'
import { useAuth } from '@/hooks/useAuth'
import { DEMO_TENANTS } from '@/lib/demoTenants'
import { renderWithProviders } from '@/test/renderWithProviders'

const KAPDA = DEMO_TENANTS.find((t) => t.slug === 'kapda-co')!
const CAREFIRST = DEMO_TENANTS.find((t) => t.slug === 'carefirst-clinic')!

function Harness() {
  const { signIn } = useAuth()
  return (
    <div>
      <button onClick={() => signIn(CAREFIRST.adminKey)}>switch to CareFirst</button>
      <OnboardingChecklist />
    </div>
  )
}

// W4C-005 (item 21, Wave 4 Codex finding PR #3): dismissing the
// checklist (or ticking "I've installed it") as one tenant must not
// affect any other tenant signed into on the same browser.
describe('OnboardingChecklist is scoped per tenant', () => {
  afterEach(() => {
    window.localStorage.clear()
    setStoredApiKey(null)
  })

  it('dismissing as Kapda Co. does not hide the checklist for CareFirst Clinic', async () => {
    const user = userEvent.setup()
    setStoredApiKey(KAPDA.adminKey)
    renderWithProviders(<Harness />)

    await waitFor(() => expect(screen.getByText('Get set up')).toBeInTheDocument())

    await user.click(screen.getByRole('button', { name: /hide setup checklist/i }))
    expect(screen.queryByText('Get set up')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /switch to carefirst/i }))

    // CareFirst Clinic's own dismissed flag was never set -- the
    // checklist must come back, not stay hidden because of Kapda's.
    await waitFor(() => expect(screen.getByText('Get set up')).toBeInTheDocument())
  })

  it('never puts the raw admin API key into a localStorage key name (Codex finding on this PR)', async () => {
    const user = userEvent.setup()
    setStoredApiKey(KAPDA.adminKey)
    renderWithProviders(<Harness />)

    await waitFor(() => expect(screen.getByText('Get set up')).toBeInTheDocument())
    await user.click(screen.getByRole('button', { name: /hide setup checklist/i }))

    const keys = Object.keys(window.localStorage)
    expect(keys.some((k) => k.includes(KAPDA.adminKey))).toBe(false)
    expect(keys.some((k) => k.startsWith('supportdesk.onboardingDismissed.'))).toBe(true)
  })
})
