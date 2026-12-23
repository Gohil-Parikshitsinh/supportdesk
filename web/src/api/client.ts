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
