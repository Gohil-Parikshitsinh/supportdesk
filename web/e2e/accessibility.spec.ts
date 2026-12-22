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
