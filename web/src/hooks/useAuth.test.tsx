import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it } from 'vitest'

import { setStoredApiKey } from '@/api/client'
import { useAuth } from '@/hooks/useAuth'
import { useHandoffQueue } from '@/hooks/useHandoffs'
import { DEMO_TENANTS } from '@/lib/demoTenants'
import { renderWithProviders } from '@/test/renderWithProviders'

const KAPDA = DEMO_TENANTS.find((t) => t.slug === 'kapda-co')!
const CAREFIRST = DEMO_TENANTS.find((t) => t.slug === 'carefirst-clinic')!

/** Mirrors exactly what `DemoTenantSwitcher` does on selection:
 * `signIn(otherTenant.adminKey)` without signing out first. */
function TenantSwitchHarness() {
  const { signIn } = useAuth()
  const queue = useHandoffQueue()
  return (
    <div>
      <button onClick={() => signIn(CAREFIRST.adminKey)}>switch to CareFirst</button>
      <ul>
        {(queue.data ?? []).map((h) => (
          <li key={h.id}>{h.customer_ref}</li>
        ))}
      </ul>
    </div>
  )
}

// W4C-003 (item 19, Wave 4 Codex finding PR #3): `DemoTenantSwitcher`
// calls `signIn` again (same function sign-in itself uses) to flip
// tenants without signing out first -- but none of this app's query
// keys include a tenant identifier (e.g. `useHandoffQueue`'s
// `['handoffs', status]`), so the previous tenant's cached data stayed
// visible under those same keys after switching.
describe('tenant switch does not leak stale cached data across tenants', () => {
  afterEach(() => {
    setStoredApiKey(null)
  })

  it('shows the new tenant\'s data, not the previous tenant\'s, after signIn() switches tenants', async () => {
    const user = userEvent.setup()
    setStoredApiKey(KAPDA.adminKey)
    renderWithProviders(<TenantSwitchHarness />)

    // Kapda Co.'s seeded handoffs use `+91-98765-...` customer refs.
    await waitFor(() => expect(screen.getByText('+91-98765-00004')).toBeInTheDocument())

    await user.click(screen.getByRole('button', { name: /switch to carefirst/i }))

    // CareFirst Clinic's seeded handoffs use `+91-9000000...` refs --
    // Kapda's refs must be gone, not just CareFirst's added alongside them.
    await waitFor(() => expect(screen.getByText('+91-9000000001')).toBeInTheDocument())
    expect(screen.queryByText(/\+91-98765-/)).not.toBeInTheDocument()
  })
})
