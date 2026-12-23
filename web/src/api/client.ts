import createClient from 'openapi-fetch'

import type { paths } from '@/api/schema'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

export const apiClient = createClient<paths>({ baseUrl: API_BASE_URL })

const API_KEY_STORAGE_KEY = 'supportdesk.apiKey'

// sessionStorage, not localStorage: per docs/DECISIONS.md P3-006, there's
// no dashboard user/session model in this phase, so "signed in" means
// "this tab holds an admin API key" and it's gone when the tab closes.
export function getStoredApiKey(): string | null {
  return window.sessionStorage.getItem(API_KEY_STORAGE_KEY)
}

export function setStoredApiKey(key: string | null): void {
  if (key) {
    window.sessionStorage.setItem(API_KEY_STORAGE_KEY, key)
  } else {
    window.sessionStorage.removeItem(API_KEY_STORAGE_KEY)
  }
}

/** Builds the Authorization header for the currently stored API key, or
 * an empty object if none is stored -- spread into a request's `headers`. */
export function authHeader(): Record<string, string> {
  const key = getStoredApiKey()
  return key ? { Authorization: `Bearer ${key}` } : {}
}

/** W4C-002 (see docs/DECISIONS.md): there is no platform-level sign-in
 * flow anywhere in the dashboard yet -- "signed in" only ever means "this
 * tab holds a *tenant* admin API key" (see `getStoredApiKey` above), and
 * nothing distinguishes a platform-scoped credential from one. Always
 * `false` for now; this is the single place to flip once a real platform
 * credential concept exists, so every platform-only UI affordance (e.g.
 * the Eval page's "Platform" scope option) can gate on one function. */
export function hasPlatformCredential(): boolean {
  return false
}
