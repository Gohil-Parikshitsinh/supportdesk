// Renders every main screen with Playwright (real Chromium, real MSW
// mocks), in light and dark mode, and saves them to docs/screenshots/.
// Run `pnpm run build && pnpm run preview -- --port 4173 --strictPort`
// (or just `pnpm run screenshots`, which does this for you) first.
import { chromium } from '@playwright/test'
import { existsSync, mkdirSync } from 'node:fs'
import { spawn } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const WEB_ROOT = path.resolve(__dirname, '..')
const OUT_DIR = path.resolve(WEB_ROOT, '..', 'docs', 'screenshots')
const BASE_URL = 'http://localhost:4173'
const ADMIN_KEY = 'sd_live_demo_kapda_co_0000000000'

const CHROMIUM_PATH = process.env.PW_CHROMIUM_PATH || '/opt/pw-browsers/chromium'

mkdirSync(OUT_DIR, { recursive: true })

function waitForServer(url, timeoutMs = 60_000) {
  const start = Date.now()
  return new Promise((resolve, reject) => {
    const tick = async () => {
      try {
        const res = await fetch(url)
        if (res.ok || res.status < 500) return resolve()
      } catch {
        // not up yet
      }
      if (Date.now() - start > timeoutMs) return reject(new Error('server did not start in time'))
      setTimeout(tick, 500)
    }
    tick()
  })
}

async function main() {
  console.log('Building...')
  await new Promise((resolve, reject) => {
    const p = spawn('pnpm', ['run', 'build'], { cwd: WEB_ROOT, stdio: 'inherit' })
    p.on('exit', (code) => (code === 0 ? resolve() : reject(new Error(`build failed (${code})`))))
  })

  console.log('Starting preview server...')
  const preview = spawn('pnpm', ['run', 'preview', '--', '--port', '4173', '--strictPort'], {
    cwd: WEB_ROOT,
    stdio: 'ignore',
  })
  await waitForServer(BASE_URL)

  const browser = await chromium.launch({
    executablePath: existsSync(CHROMIUM_PATH) ? CHROMIUM_PATH : undefined,
    args: existsSync(CHROMIUM_PATH) ? ['--no-sandbox'] : [],
  })

  // sessionStorage (what sign-in state lives in, per docs/DECISIONS.md
  // P3-006) is scoped to one top-level browsing context, not shared
  // across `context.newPage()` calls even within the same
  // BrowserContext -- so every screenshot for a given theme reuses one
  // `page` and navigates with `goto`, rather than opening a fresh page
  // per screen (which would bounce back to /sign-in every time).
  async function shot(page, route, name, { width = 1440, height = 900 } = {}) {
    await page.setViewportSize({ width, height })
    await page.goto(`${BASE_URL}${route}`)
    await page.waitForTimeout(900)
    await page.screenshot({ path: path.join(OUT_DIR, `${name}.png`) })
  }

  // Every signed-in screen, at both breakpoints, in both themes -- the
  // audit rubric (docs/DESIGN.md "UI audit") requires 375px and 1440px,
  // light and dark, per screen, not just a representative few.
  for (const theme of ['light', 'dark']) {
    const context = await browser.newContext()
    await context.addInitScript((t) => window.localStorage.setItem('supportdesk.theme', t), theme)

    const page = await context.newPage()
    await page.goto(`${BASE_URL}/sign-in`)
    await page.fill('#apiKey', ADMIN_KEY)
    await page.click('button[type=submit]')
    await page.waitForTimeout(500)

    // Grab a real conversation id for the detail screen.
    await page.goto(`${BASE_URL}/conversations`)
    await page.waitForTimeout(500)
    const firstLink = await page.locator('a[href^="/conversations/"]').first().getAttribute('href')

    const routes = [
      ['/overview', 'overview'],
      ['/knowledge-base', 'knowledge-base'],
      ['/config', 'config'],
      ['/tools', 'tools'],
      ['/webhooks', 'webhooks'],
      ['/api-keys', 'api-keys'],
      ['/conversations', 'conversations'],
      [firstLink, 'conversation-detail'],
      ['/handoffs', 'handoffs'],
      ['/eval', 'eval'],
      ['/playground', 'playground'],
      ['/styleguide', 'styleguide'],
    ]

    for (const [route, name] of routes) {
      if (!route) continue
      await shot(page, route, `${name}-${theme}`)
      await shot(page, route, `${name}-${theme}-mobile`, { width: 375, height: 812 })
    }

    await context.close()
  }

  // Sign-in and the public landing page, signed out, both themes.
  for (const theme of ['light', 'dark']) {
    const context = await browser.newContext()
    await context.addInitScript((t) => window.localStorage.setItem('supportdesk.theme', t), theme)
    const page = await context.newPage()
    await shot(page, '/sign-in', `sign-in-${theme}`)
    await shot(page, '/sign-in', `sign-in-${theme}-mobile`, { width: 375, height: 812 })
    await shot(page, '/', `landing-${theme}`)
    await shot(page, '/', `landing-${theme}-mobile`, { width: 375, height: 812 })
    await context.close()
  }

  await browser.close()
  preview.kill()
  console.log(`Done. Screenshots in ${OUT_DIR}`)
}

main().catch((err) => {
  console.error(err)
  process.exit(1)
})
