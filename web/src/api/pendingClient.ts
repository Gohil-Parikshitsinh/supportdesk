/**
 * Thin typed fetch wrapper for pending (Phase 1/2/4/5) endpoints -- these
 * aren't in `schema.d.ts` (nothing to generate from yet), so they can't
 * go through `openapi-fetch`'s `apiClient`. Shapes come from
 * `@/api/pending`. Every call goes through the same MSW-interceptable
 * `fetch`, so no extra plumbing is needed to mock these in dev/test.
 */
import { authHeader } from '@/api/client'
import { resolveApiBaseUrl } from '@/lib/apiBase'

export class ApiError extends Error {
  status: number
  code: string
  details: unknown

  constructor(status: number, code: string, message: string, details: unknown) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

interface ErrorEnvelope {
  error: { code: string; message: string; details?: unknown }
}

function isErrorEnvelope(value: unknown): value is ErrorEnvelope {
  return typeof value === 'object' && value !== null && 'error' in value
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE'
  body?: unknown
  /** Set when sending a `FormData` body (file upload) -- skips JSON
   * stringify/Content-Type so the browser sets the multipart boundary. */
  formData?: FormData
  query?: Record<string, string | number | undefined>
}

export async function pendingRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  // W4C-001: resolve against window.location.origin when the configured
  // base is empty/unset, rather than throwing on `new URL(path, '')`.
  const url = new URL(path, resolveApiBaseUrl())
  if (options.query) {
    for (const [key, value] of Object.entries(options.query)) {
      if (value !== undefined) url.searchParams.set(key, String(value))
    }
  }

  const headers: Record<string, string> = { ...authHeader() }
  let body: BodyInit | undefined
  if (options.formData) {
    body = options.formData
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.body)
  }

  const response = await fetch(url, { method: options.method ?? 'GET', headers, body })

  if (response.status === 204) {
    return undefined as T
  }

  const text = await response.text()
  const data: unknown = text ? JSON.parse(text) : undefined

  if (!response.ok) {
    if (isErrorEnvelope(data)) {
      throw new ApiError(response.status, data.error.code, data.error.message, data.error.details)
    }
    throw new ApiError(response.status, 'unknown_error', `Request failed (${response.status})`, data)
  }

  return data as T
}
