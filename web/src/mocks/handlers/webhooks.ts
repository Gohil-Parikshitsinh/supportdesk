import { HttpResponse, http } from 'msw'

import type { WebhookCreateRequest, WebhookUpdateRequest } from '@/api/pending'
import { getTenantState, mockId, resolveTenantFromKey } from '@/mocks/fixtures'

function unauthorized() {
  return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing key', details: {} } }, { status: 401 })
}

export const webhookHandlers = [
  http.get('*/v1/webhooks', ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    return HttpResponse.json(getTenantState(resolved.tenant.slug).webhookEndpoints)
  }),

  http.post('*/v1/webhooks', async ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as WebhookCreateRequest
    if (!body.url || body.events.length === 0) {
      return HttpResponse.json(
        { error: { code: 'validation_error', message: 'url and at least one event are required', details: {} } },
        { status: 422 },
      )
    }
    const state = getTenantState(resolved.tenant.slug)
    const secret = `whsec_${Math.random().toString(36).slice(2, 10)}${Math.random().toString(36).slice(2, 10)}`
    const endpoint = {
      id: mockId('wh'),
      url: body.url,
      events: body.events,
      enabled: true,
      created_at: new Date().toISOString(),
      signing_secret: secret, // present only in this creation response
    }
    state.webhookEndpoints.push({ ...endpoint, signing_secret: null })
    state.webhookDeliveries[endpoint.id] = []
    return HttpResponse.json(endpoint, { status: 201 })
  }),

  http.patch('*/v1/webhooks/:id', async ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as WebhookUpdateRequest
    const state = getTenantState(resolved.tenant.slug)
    const endpoint = state.webhookEndpoints.find((w) => w.id === params.id)
    if (!endpoint) return HttpResponse.json({ error: { code: 'not_found', message: 'Webhook not found', details: {} } }, { status: 404 })
    if (typeof body.url === 'string') endpoint.url = body.url
    if (body.events) endpoint.events = body.events
    if (typeof body.enabled === 'boolean') endpoint.enabled = body.enabled
    return HttpResponse.json(endpoint)
  }),

  http.delete('*/v1/webhooks/:id', ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const state = getTenantState(resolved.tenant.slug)
    const idx = state.webhookEndpoints.findIndex((w) => w.id === params.id)
    if (idx === -1) return HttpResponse.json({ error: { code: 'not_found', message: 'Webhook not found', details: {} } }, { status: 404 })
    state.webhookEndpoints.splice(idx, 1)
    delete state.webhookDeliveries[String(params.id)]
    return new HttpResponse(null, { status: 204 })
  }),

  http.get('*/v1/webhooks/:id/deliveries', ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const state = getTenantState(resolved.tenant.slug)
    return HttpResponse.json(state.webhookDeliveries[String(params.id)] ?? [])
  }),

  http.post('*/v1/webhooks/:id/test', ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const state = getTenantState(resolved.tenant.slug)
    const endpoint = state.webhookEndpoints.find((w) => w.id === params.id)
    if (!endpoint) return HttpResponse.json({ error: { code: 'not_found', message: 'Webhook not found', details: {} } }, { status: 404 })
    const succeeded = Math.random() > 0.3
    const delivery = {
      id: mockId('whd'),
      event: 'action.executed' as const,
      status: succeeded ? ('succeeded' as const) : ('failed' as const),
      attempts: succeeded ? 1 : 3,
      last_error: succeeded ? null : 'connect ETIMEDOUT',
      created_at: new Date().toISOString(),
      delivered_at: succeeded ? new Date().toISOString() : null,
    }
    const list = state.webhookDeliveries[endpoint.id] ?? []
    list.unshift(delivery)
    state.webhookDeliveries[endpoint.id] = list
    return HttpResponse.json(delivery, { status: 201 })
  }),
]
