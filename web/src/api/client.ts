import createClient from 'openapi-fetch'

import type { paths } from '@/api/schema'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

export const apiClient = createClient<paths>({ baseUrl: API_BASE_URL })

const API_KEY_STORAGE_KEY = 'supportdesk.apiKey'

export function getStoredApiKey(): string | null {
  return window.localStorage.getItem(API_KEY_STORAGE_KEY)
}

export function setStoredApiKey(key: string | null): void {
  if (key) {
    window.localStorage.setItem(API_KEY_STORAGE_KEY, key)
  } else {
    window.localStorage.removeItem(API_KEY_STORAGE_KEY)
  }
}

/** Builds the Authorization header for the currently stored API key, or
 * an empty object if none is stored -- spread into a request's `headers`. */
export function authHeader(): Record<string, string> {
  const key = getStoredApiKey()
  return key ? { Authorization: `Bearer ${key}` } : {}
}
