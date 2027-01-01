import { expect, type Page } from '@playwright/test'

export const KAPDA_ADMIN_KEY = 'sd_live_demo_kapda_co_0000000000'

export async function signIn(page: Page, key: string = KAPDA_ADMIN_KEY) {
  await page.goto('/sign-in')
  await page.getByLabel(/admin api key/i).fill(key)
  await page.getByRole('button', { name: /^sign in$/i }).click()
  await expect(page).toHaveURL('/overview')
  await expect(page.getByText('Kapda Co.', { exact: true })).toBeVisible()
}
