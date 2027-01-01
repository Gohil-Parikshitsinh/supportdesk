import { HttpResponse, http } from 'msw'

import type { ToolImportReport, ToolImportRequest, ToolPatchRequest, ToolSecretRequest } from '@/api/pending'
import { getTenantState, mockId, resolveTenantFromKey } from '@/mocks/fixtures'

function unauthorized() {
  return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing key', details: {} } }, { status: 401 })
}

/** Finds `operationId: name` lines in a pasted OpenAPI YAML/JSON spec, as
 * a stand-in for real spec parsing -- good enough to produce a believable
 * import report without a full OpenAPI parser dependency. */
function extractOperationIds(specText: string): string[] {
  const matches = [...specText.matchAll(/operationId["\s:]+["']?([a-zA-Z0-9_]+)["']?/g)]
  return matches.map((m) => m[1]).filter((v): v is string => Boolean(v))
}

export const toolsHandlers = [
  http.post('*/v1/tools/import', async ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as ToolImportRequest
    const state = getTenantState(resolved.tenant.slug)

    if (!body.spec_text && !body.url) {
      return HttpResponse.json(
        { error: { code: 'validation_error', message: 'Provide spec_text or url', details: {} } },
        { status: 422 },
      )
    }

    const existingNames = new Set(state.tools.map((t) => t.name))
    const ids = body.spec_text ? extractOperationIds(body.spec_text) : [`${resolved.tenant.slug}_imported_endpoint`]
    const report: ToolImportReport = { added: [], changed: [], removed: [], skipped: [] }

    for (const name of ids.length > 0 ? ids : [`${resolved.tenant.slug}_imported_endpoint`]) {
      if (existingNames.has(name)) {
        report.changed.push(name)
        continue
      }
      state.tools.push({
        id: mockId('tool'),
        name,
        method: 'POST',
        path: `/${name}`,
        description: `Imported from ${body.url ?? 'pasted spec'}.`,
        enabled: true,
        parameters_schema: { type: 'object', properties: {}, required: [] },
        has_secret: false,
        secret_set_at: null,
      })
      report.added.push(name)
    }

    return HttpResponse.json(report)
  }),

  http.get('*/v1/tools', ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    return HttpResponse.json(getTenantState(resolved.tenant.slug).tools)
  }),

  http.patch('*/v1/tools/:id', async ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as ToolPatchRequest
    const state = getTenantState(resolved.tenant.slug)
    const tool = state.tools.find((t) => t.id === params.id)
    if (!tool) return HttpResponse.json({ error: { code: 'not_found', message: 'Tool not found', details: {} } }, { status: 404 })
    if (typeof body.enabled === 'boolean') tool.enabled = body.enabled
    if (typeof body.description === 'string') tool.description = body.description
    return HttpResponse.json(tool)
  }),

  http.put('*/v1/tools/:id/secret', async ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as ToolSecretRequest
    if (!body.value.trim()) {
      return HttpResponse.json({ error: { code: 'validation_error', message: 'value is required', details: {} } }, { status: 422 })
    }
    const state = getTenantState(resolved.tenant.slug)
    const tool = state.tools.find((t) => t.id === params.id)
    if (!tool) return HttpResponse.json({ error: { code: 'not_found', message: 'Tool not found', details: {} } }, { status: 404 })
    tool.has_secret = true
    tool.secret_set_at = new Date().toISOString()
    return new HttpResponse(null, { status: 204 })
  }),
]
