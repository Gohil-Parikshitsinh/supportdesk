import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { SignInPage } from '@/pages/SignInPage'
import { renderWithProviders } from '@/test/renderWithProviders'

describe('SignInPage', () => {
  beforeEach(() => {
    window.sessionStorage.clear()
  })

  it('rejects an empty submission', async () => {
    const user = userEvent.setup()
    renderWithProviders(<SignInPage />, { route: '/sign-in' })

    await user.click(screen.getByRole('button', { name: /sign in/i }))

    expect(await screen.findByText(/enter your admin api key/i)).toBeInTheDocument()
  })

  it('rejects a key that does not look like an admin or widget key', async () => {
    const user = userEvent.setup()
    renderWithProviders(<SignInPage />, { route: '/sign-in' })

    await user.type(screen.getByLabelText(/admin api key/i), 'not-a-real-key')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    expect(await screen.findByText(/admin keys look like/i)).toBeInTheDocument()
  })

  it('rejects a widget key with a specific message instead of signing in', async () => {
    const user = userEvent.setup()
    renderWithProviders(<SignInPage />, { route: '/sign-in' })

    await user.type(screen.getByLabelText(/admin api key/i), 'sd_pub_demo_kapda_co_0000000000')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    expect(await screen.findByText(/that looks like a widget key/i)).toBeInTheDocument()
    expect(window.sessionStorage.getItem('supportdesk.apiKey')).toBeNull()
  })

  it('stores a valid admin key in sessionStorage on sign in', async () => {
    const user = userEvent.setup()
    renderWithProviders(<SignInPage />, { route: '/sign-in' })

    await user.type(screen.getByLabelText(/admin api key/i), 'sd_live_demo_kapda_co_0000000000')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    await waitFor(() => {
      expect(window.sessionStorage.getItem('supportdesk.apiKey')).toBe('sd_live_demo_kapda_co_0000000000')
    })
  })
})
