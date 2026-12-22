/**
 * Phase 0's own endpoints (/health, /ready, /v1/me, /v1/api-keys) already
 * exist on the real API and should hit it in a real deployment -- but
 * when running purely against mocks (local demo without docker, CI
 * Playwright/Vitest runs) there's no real API to call, so these are
 * mocked too whenever MSW is on at all (not gated by a `PHASE0` flag:
 * there's nothing "pending" about them, they just need *something* to
 * answer while the dashboard is explored without the real backend).
 */
import { HttpResponse, http } from 'msw'

import { getTenantState, resolveTenantFromKey } from '@/mocks/fixtures'

function authHeaderFrom(request: Request): string | null {
  return request.headers.get('authorization')
}

function unauthorized() {
  return HttpResponse.json(
    { error: { code: 'unauthorized', message: 'API key is missing or invalid', details: {} } },
    { status: 401 },
  )
}

export const phase0Handlers = [
  http.get('*/health', () => HttpResponse.json({ status: 'ok' })),

  http.get('*/ready', () =>
    HttpResponse.json({
      status: 'ok',
      checks: {
        database: { ok: true, error: null },
        redis: { ok: true, error: null },
      },
    }),
  ),

  http.get('*/v1/me', ({ request }) => {
    const resolved = resolveTenantFromKey(authHeaderFrom(request))
    if (!resolved) return unauthorized()
    return HttpResponse.json({
      tenant_id: resolved.tenant.id,
      tenant_name: resolved.tenant.name,
      tenant_slug: resolved.tenant.slug,
      key_id: 'mock-key-id',
      scopes: resolved.scopes,
    })
  }),

  http.get('*/v1/api-keys', ({ request }) => {
    const resolved = resolveTenantFromKey(authHeaderFrom(request))
    if (!resolved) return unauthorized()
    const state = getTenantState(resolved.tenant.slug)
    return HttpResponse.json(state.apiKeys)
  }),

  http.post('*/v1/api-keys', async ({ request }) => {
    const resolved = resolveTenantFromKey(authHeaderFrom(request))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as { admin: boolean; name: string }
    const state = getTenantState(resolved.tenant.slug)
    const prefix = body.admin ? 'sd_live_' : 'sd_pub_'
    const raw = `${prefix}${Math.random().toString(36).slice(2, 10)}${Math.random().toString(36).slice(2, 10)}`
    const created = {
      id: `key_${Math.random().toString(36).slice(2, 10)}`,
      name: body.name,
      key_prefix: raw.slice(0, 12),
      scopes: body.admin ? ['admin'] : ['widget'],
      created_at: new Date().toISOString(),
      revoked_at: null,
      last_used_at: null,
    }
    state.apiKeys.push(created)
    return HttpResponse.json({ ...created, key: raw }, { status: 201 })
  }),

  http.delete('*/v1/api-keys/:id', ({ request, params }) => {
    const resolved = resolveTenantFromKey(authHeaderFrom(request))
    if (!resolved) return unauthorized()
    const state = getTenantState(resolved.tenant.slug)
    const found = state.apiKeys.find((k) => k.id === params.id)
    if (!found) {
      return HttpResponse.json(
        { error: { code: 'not_found', message: 'API key not found', details: {} } },
        { status: 404 },
      )
    }
    found.revoked_at = new Date().toISOString()
    return new HttpResponse(null, { status: 204 })
  }),
]
