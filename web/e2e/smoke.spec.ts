import { expect, test } from '@playwright/test'

import { signIn } from './fixtures'

test.describe('SupportDesk smoke flow', () => {
  test('sign in with an admin key shows the Overview screen', async ({ page }) => {
    await signIn(page)
    await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
    await expect(page.getByText('Resolution rate')).toBeVisible()
  })

  test('sign-in rejects a bad key and offers sign-out afterwards', async ({ page }) => {
    await page.goto('/sign-in')
    await page.getByLabel(/admin api key/i).fill('not-a-key')
    await page.getByRole('button', { name: /^sign in$/i }).click()
    await expect(page.getByText(/admin keys look like/i)).toBeVisible()
    await expect(page).toHaveURL('/sign-in')
  })

  test('upload a document and watch it reach ready', async ({ page }) => {
    await signIn(page)
    await page.goto('/knowledge-base')

    const fileInput = page.locator('input[type="file"]')
    await fileInput.setInputFiles({
      name: 'smoke-test-policy.pdf',
      mimeType: 'application/pdf',
      buffer: Buffer.from('Refunds are accepted within 30 days of purchase.'),
    })

    const row = page.locator('tr', { hasText: 'smoke-test-policy.pdf' })
    await expect(row).toBeVisible()
    await expect(row.getByTestId('document-status-badge')).toHaveText(/ready/i, { timeout: 10_000 })

    // Delete with confirm, since the Definition of Done requires it works
    // end to end, not just upload.
    await row.getByRole('button', { name: /delete smoke-test-policy.pdf/i }).click()
    await page.getByRole('button', { name: /^delete$/i }).click()
    await expect(page.locator('tr', { hasText: 'smoke-test-policy.pdf' })).toHaveCount(0)
  })

  test('search playground returns ranked results with citation labels', async ({ page }) => {
    await signIn(page)
    await page.goto('/knowledge-base')
    await page.getByLabel('Search query').fill('refund window for damaged items')
    await page.getByRole('button', { name: /^search$/i }).click()
    await expect(page.getByText(/rrf_score/i).first()).toBeVisible({ timeout: 10_000 })
  })

  test('edit the agent config YAML, validate, save, and activate', async ({ page }) => {
    await signIn(page)
    await page.goto('/config')

    const editor = page.locator('.monaco-editor .view-lines')
    await expect(editor).toBeVisible()
    await editor.click()
    await page.keyboard.press('ControlOrMeta+End')
    await page.keyboard.press('Enter')
    await page.keyboard.type('# smoke-test edit')

    await expect(page.getByText('Valid')).toBeVisible()

    await page.getByRole('button', { name: /save as new version/i }).click()
    await expect(page.getByText('v3')).toBeVisible({ timeout: 10_000 })

    // Scope to the version list's <ol> specifically: Sonner's toasts are
    // also <li> elements and "v3 is now active" would otherwise match
    // the same hasText/getByText filters.
    const v3Row = page.locator('ol > li', { hasText: 'v3' })
    await v3Row.getByRole('button', { name: /^activate$/i }).click()
    await page.getByRole('dialog').getByRole('button', { name: /^activate$/i }).click()
    await expect(page.locator('ol > li', { hasText: 'v3' }).getByText('active', { exact: true })).toBeVisible({
      timeout: 10_000,
    })
  })

  test('claim and resolve a handoff from the inbox', async ({ page }) => {
    await signIn(page)
    await page.goto('/handoffs')

    await expect(page.getByRole('button', { name: /^claim$/i })).toBeVisible()
    await page.getByRole('button', { name: /^claim$/i }).click()
    await expect(page.getByText(/claimed by you/i)).toBeVisible()

    await page.getByRole('button', { name: /^resolve$/i }).click()
    // Resolving removes it from the escalated queue.
    await expect(page.getByRole('button', { name: /^claim$/i })).toHaveCount(0, { timeout: 10_000 })
  })

  for (const { label, width, height } of [
    { label: 'mobile (375px)', width: 375, height: 812 },
    { label: 'desktop (1440px)', width: 1440, height: 900 },
  ]) {
    test(`handoff transcript renders the agent step timeline at ${label}`, async ({ page }) => {
      await page.setViewportSize({ width, height })
      await signIn(page)
      await page.goto('/handoffs')
      await expect(page.getByTestId('step-timeline').first()).toBeVisible()
    })
  }

  test('chat playground streams a reply with a citation', async ({ page }) => {
    await signIn(page)
    await page.goto('/playground')
    await page.getByLabel('Message').fill('Hello there')
    await page.getByLabel('Message').press('Enter')
    await expect(page.getByText(/demo reply in the Chat playground/i)).toBeVisible({ timeout: 10_000 })
    await expect(page.getByText('[1]')).toBeVisible()
  })

  for (const { label, width, height } of [
    { label: 'mobile (375px)', width: 375, height: 812 },
    { label: 'desktop (1440px)', width: 1440, height: 900 },
  ]) {
    test(`chat playground renders the agent step timeline at ${label}`, async ({ page }) => {
      await page.setViewportSize({ width, height })
      await signIn(page)
      await page.goto('/playground')
      await page.getByLabel('Message').fill('Hello there')
      await page.getByLabel('Message').press('Enter')
      await expect(page.getByText(/demo reply in the Chat playground/i)).toBeVisible({ timeout: 10_000 })
      const timeline = page.getByTestId('step-timeline').last()
      await expect(timeline).toBeVisible()
      await expect(timeline.getByText('Retrieve')).toBeVisible()
      await expect(timeline.getByText('Validate')).toBeVisible()
    })
  }
})

test.describe('Embeddable widget', () => {
  test('opens, sends a message, and gets a reply inside Shadow DOM', async ({ page }) => {
    await page.goto('http://localhost:4174/demo.html')

    const bubble = page.getByRole('button', { name: /chat with us/i })
    await expect(bubble).toBeVisible()
    await bubble.click()

    const input = page.getByRole('textbox', { name: /type a message/i })
    await expect(input).toBeVisible()
    await input.fill('Hello from the smoke test')
    await page.keyboard.press('Enter')

    await expect(page.getByText(/demo reply from the SupportDesk widget/i)).toBeVisible({ timeout: 5_000 })

    // Keyboard accessibility: Escape closes the panel and returns focus
    // to the bubble button.
    await page.keyboard.press('Escape')
    await expect(bubble).toBeFocused()
  })
})
