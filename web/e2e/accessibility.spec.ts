import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'

import { signIn } from './fixtures'

const ROUTES = [
  '/overview',
  '/knowledge-base',
  '/tools',
  '/webhooks',
  '/api-keys',
  '/conversations',
  '/handoffs',
  '/eval',
  // Wave 3 fix round 1: these two were missing from this list, which is
  // exactly how the chat playground's icon-only send button (no
  // accessible name -- a critical axe violation in both themes) went
  // uncaught through every previous gate run.
  '/config',
  '/playground',
]

test.describe('Accessibility (axe)', () => {
  for (const route of ROUTES) {
    test(`${route} has no critical/serious violations`, async ({ page }) => {
      await signIn(page)
      await page.goto(route)
      await page.waitForLoadState('networkidle')

      const results = await new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa'])
        .exclude('.monaco-editor') // third-party widget, audited upstream
        .analyze()

      const serious = results.violations.filter((v) => v.impact === 'critical' || v.impact === 'serious')
      expect(serious, JSON.stringify(serious, null, 2)).toEqual([])
    })
  }

  test('the signed-out landing page has no critical/serious violations', async ({ page }) => {
    await page.goto('/')
    await page.waitForLoadState('networkidle')
    const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze()
    const serious = results.violations.filter((v) => v.impact === 'critical' || v.impact === 'serious')
    expect(serious, JSON.stringify(serious, null, 2)).toEqual([])
  })

  // Wave 3 fix round 1: an independent reviewer found that Radix's
  // Dialog/Select/DropdownMenu portal their open content straight to
  // `document.body` -- a DOM-tree sibling of the `.theme-green` wrapper,
  // not a descendant -- so they silently kept the old indigo tokens.
  // Fixed by toggling `theme-green` on `document.body` itself
  // (App.tsx's `GreenThemeLayout`). These two tests open a real portaled
  // dialog and a real portaled select and check the rendered color, not
  // just that the fix compiles.
  test('a portaled dialog (API keys "Create key") inherits the green theme', async ({ page }) => {
    await signIn(page)
    await page.goto('/api-keys')
    await page.getByRole('button', { name: 'Create key' }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()

    const insideThemeGreen = await dialog.evaluate((el) => el.closest('.theme-green') !== null)
    expect(insideThemeGreen).toBe(true)

    const createButton = dialog.getByRole('button', { name: 'Create' })
    const bg = await createButton.evaluate((el) => getComputedStyle(el).backgroundColor)
    // #1F7A5C -- fails this assertion if the dialog falls back to the
    // un-scoped indigo `--primary` instead.
    expect(bg).toBe('rgb(31, 122, 92)')
  })

  test('a portaled select (handoff inbox "Reason" filter) inherits the green theme', async ({ page }) => {
    await signIn(page)
    await page.goto('/handoffs')
    await page.getByLabel('Filter by reason').click()
    const listbox = page.getByRole('listbox')
    await expect(listbox).toBeVisible()
    const insideThemeGreen = await listbox.evaluate((el) => el.closest('.theme-green') !== null)
    expect(insideThemeGreen).toBe(true)
  })

  test('sign-in form inputs have labels and visible focus', async ({ page }) => {
    await page.goto('/sign-in')
    const input = page.getByLabel(/admin api key/i)
    await expect(input).toBeVisible()
    await input.focus()
    await expect(input).toBeFocused()

    const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze()
    const serious = results.violations.filter((v) => v.impact === 'critical' || v.impact === 'serious')
    expect(serious, JSON.stringify(serious, null, 2)).toEqual([])
  })
})
