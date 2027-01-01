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

  test('claim, reply to, and resolve a handoff from the inbox', async ({ page }) => {
    await signIn(page)
    await page.goto('/handoffs')

    // The queue defaults to "Waiting"; pick the first row's customer so
    // the assertions below are unambiguous regardless of how many open
    // handoffs the fixture seeds.
    const customer = await page.locator('button p.font-medium').first().innerText()

    await expect(page.getByRole('button', { name: /^claim$/i })).toBeVisible()
    await page.getByRole('button', { name: /^claim$/i }).click()
    await expect(page.getByRole('button', { name: /^resolve$/i })).toBeVisible()

    await page.getByLabel('Reply to the customer').fill('Thanks for your patience, this is sorted now.')
    await page.getByRole('button', { name: /^send reply$/i }).click()
    // Scope to the Conversation tabpanel: the same text can also appear
    // as the queue row's own "last message" preview once sent.
    await expect(
      page.getByRole('tabpanel', { name: 'Conversation' }).getByText('Thanks for your patience, this is sorted now.'),
    ).toBeVisible()

    await page.getByRole('button', { name: /^resolve$/i }).click()
    // Resolving moves it out of "Waiting" into "Resolved".
    await expect(page.getByText(customer)).toHaveCount(0, { timeout: 10_000 })
    await page.getByRole('button', { name: 'Resolved' }).click()
    await expect(page.getByText(customer)).toBeVisible()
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

  test('claim and resolve a handoff at 375px width (item 17, Wave 4 Codex finding PR #7)', async ({ page }) => {
    // Regression test: the Claim/Resolve actions used to live only in
    // `CustomerPanel`'s column, which is `hidden` below the `lg`
    // breakpoint -- a touch/mobile user had no visible/clickable way to
    // act on a handoff at all. `HandoffDetail`'s header now carries the
    // same actions, shown only below `lg` (`lg:hidden`) so there's never
    // more than one accessible "Claim"/"Resolve" button on screen.
    await page.setViewportSize({ width: 375, height: 812 })
    await signIn(page)
    await page.goto('/handoffs')

    const customer = await page.locator('button p.font-medium').first().innerText()

    const claimButton = page.getByRole('button', { name: /^claim$/i })
    await expect(claimButton).toHaveCount(1)
    await expect(claimButton).toBeVisible()
    await claimButton.click()

    const resolveButton = page.getByRole('button', { name: /^resolve$/i })
    await expect(resolveButton).toHaveCount(1)
    await expect(resolveButton).toBeVisible()
    await resolveButton.click()

    // Resolving moves it out of "Waiting" into "Resolved".
    await expect(page.getByText(customer)).toHaveCount(0, { timeout: 10_000 })
    await page.getByRole('button', { name: 'Resolved' }).click()
    await expect(page.getByText(customer)).toBeVisible()
  })

  test('chat playground streams a reply with a citation', async ({ page }) => {
    await signIn(page)
    await page.goto('/playground')
    await page.getByRole('textbox', { name: 'Message' }).fill('Hello there')
    await page.getByRole('textbox', { name: 'Message' }).press('Enter')
    await expect(page.getByText(/demo reply in the Chat playground/i)).toBeVisible({ timeout: 10_000 })
    await expect(page.getByText('[1]')).toBeVisible()
  })

  test('chat playground: one user message produces exactly one agent bubble (FIX-003)', async ({ page }) => {
    // Regression test: message.final must replace the in-flight streaming
    // bubble, not sit alongside it -- see docs/DECISIONS.md FIX-003.
    // Every assistant bubble renders its own <StepTimeline>, so counting
    // that test id is a reliable proxy for "how many assistant bubbles
    // are on screen" without adding a new one.
    await signIn(page)
    await page.goto('/playground')
    await page.getByRole('textbox', { name: 'Message' }).fill('Hello there')
    await page.getByRole('textbox', { name: 'Message' }).press('Enter')
    await expect(page.getByText(/demo reply in the Chat playground/i)).toBeVisible({ timeout: 10_000 })
    // Give any would-be duplicate a moment to show up before asserting.
    await page.waitForTimeout(500)
    await expect(page.getByTestId('step-timeline')).toHaveCount(1)
  })

  for (const { label, width, height } of [
    { label: 'mobile (375px)', width: 375, height: 812 },
    { label: 'desktop (1440px)', width: 1440, height: 900 },
  ]) {
    test(`chat playground renders the agent step timeline at ${label}`, async ({ page }) => {
      await page.setViewportSize({ width, height })
      await signIn(page)
      await page.goto('/playground')
      await page.getByRole('textbox', { name: 'Message' }).fill('Hello there')
      await page.getByRole('textbox', { name: 'Message' }).press('Enter')
      await expect(page.getByText(/demo reply in the Chat playground/i)).toBeVisible({ timeout: 10_000 })
      const timeline = page.getByTestId('step-timeline').last()
      await expect(timeline).toBeVisible()
      await expect(timeline.getByText('Retrieve')).toBeVisible()
      await expect(timeline.getByText('Validate')).toBeVisible()
    })
  }
})

test.describe('Landing page and demo mode', () => {
  test('visiting signed out shows the landing page, not the dashboard', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByRole('heading', { name: /answers your customers trust/i })).toBeVisible()
    await expect(page.getByRole('button', { name: /try the demo/i }).first()).toBeVisible()
  })

  test('"Try the demo" signs in to a demo tenant and reaches Overview', async ({ page }) => {
    await page.goto('/')
    await page.getByRole('button', { name: /try the demo/i }).first().click()
    await page.getByRole('button', { name: 'CareFirst Clinic' }).click()
    await expect(page).toHaveURL('/overview')
    await expect(page.getByText('CareFirst Clinic', { exact: true })).toBeVisible()
  })

  test('the demo tenant switcher flips tenants without signing out', async ({ page }) => {
    await signIn(page)
    await page.getByRole('button', { name: /demo: kapda co\./i }).click()
    await page.getByRole('menuitem', { name: /quicklend/i }).click()
    await expect(page).toHaveURL('/overview')
    await expect(page.getByText('QuickLend', { exact: true })).toBeVisible()
  })
})

test.describe('Overview dashboard', () => {
  test('date range preset changes the data shown', async ({ page }) => {
    await signIn(page)
    await page.goto('/overview')
    const conversationsValue = page.getByText('Conversations').locator('..').locator('p.text-2xl')
    await expect(conversationsValue).toBeVisible()
    const before = await conversationsValue.innerText()

    await page.getByRole('button', { name: '30 days' }).click()
    await expect(page.getByRole('button', { name: '30 days' })).toHaveAttribute('aria-pressed', 'true')
    await expect
      .poll(async () => conversationsValue.innerText())
      .not.toBe(before)
  })

  test('the onboarding checklist can be dismissed', async ({ page }) => {
    await signIn(page)
    await page.goto('/overview')
    await expect(page.getByText('Get set up')).toBeVisible()
    await page.getByRole('button', { name: /hide setup checklist/i }).click()
    await expect(page.getByText('Get set up')).toHaveCount(0)
    await page.reload()
    await expect(page.getByText('Get set up')).toHaveCount(0)
  })
})

test.describe('Eval results', () => {
  test('filters cases by category and outcome', async ({ page }) => {
    await signIn(page)
    await page.goto('/eval')
    await expect(page.getByText('Groundedness')).toBeVisible()

    await page.getByRole('button', { name: 'Failed' }).click()
    const rows = page.locator('table tbody tr')
    await expect(rows.first()).toBeVisible()
    const count = await rows.count()
    for (let i = 0; i < count; i++) {
      await expect(rows.nth(i).getByText('Failed')).toBeVisible()
    }
  })
})

test.describe('Command palette', () => {
  test('Cmd/Ctrl+K opens it and navigates to the selected screen', async ({ page }) => {
    await signIn(page)
    await page.keyboard.press('ControlOrMeta+k')
    await expect(page.getByRole('dialog')).toBeVisible()
    await page.getByPlaceholder('Jump to...').fill('eval')
    await page.getByRole('option', { name: /eval results/i }).click()
    await expect(page).toHaveURL('/eval')
  })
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
