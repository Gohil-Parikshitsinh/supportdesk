import { existsSync } from 'node:fs'

import { defineConfig, devices } from '@playwright/test'

// Ports deliberately distinct from 5173/8000/5432/6379, which other
// phases' worktrees may be using concurrently in this sandbox.
const DASHBOARD_PORT = 4173
const WIDGET_PORT = 4174

// This sandbox ships a pre-installed Chromium at a fixed path (see this
// repo's own CI/dev notes) instead of letting Playwright download one.
// CI (and any other machine) has no such path, so only pin it when it's
// actually present; otherwise fall back to Playwright's normal
// managed-browser resolution (`playwright install chromium`).
const SANDBOX_CHROMIUM_PATH = process.env.PW_CHROMIUM_PATH || '/opt/pw-browsers/chromium'
const chromiumExecutablePath = existsSync(SANDBOX_CHROMIUM_PATH) ? SANDBOX_CHROMIUM_PATH : undefined

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  retries: process.env.CI ? 1 : 0,
  reporter: 'list',
  timeout: 30_000,
  use: {
    baseURL: `http://localhost:${DASHBOARD_PORT}`,
    trace: 'retain-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        launchOptions: {
          executablePath: chromiumExecutablePath,
          args: chromiumExecutablePath ? ['--no-sandbox'] : [],
        },
      },
    },
  ],
  webServer: [
    {
      command: `pnpm run build && pnpm run preview -- --port ${DASHBOARD_PORT} --strictPort`,
      // FIX-001: e2e always runs against MSW, regardless of whatever
      // web/.env (now gitignored, defaults to false for the real Docker
      // stack) does or doesn't say -- this is e2e's "own config" for
      // mocks, independent of the app's real-stack default.
      env: { VITE_USE_MOCKS: 'true' },
      port: DASHBOARD_PORT,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      stdout: 'pipe',
    },
    {
      command: `pnpm --dir ../widget run build && PORT=${WIDGET_PORT} pnpm --dir ../widget run serve:demo`,
      port: WIDGET_PORT,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
      stdout: 'pipe',
    },
  ],
})
