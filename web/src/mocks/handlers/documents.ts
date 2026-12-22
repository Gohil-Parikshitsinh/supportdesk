import { HttpResponse, http } from 'msw'

import type { DocumentSummary } from '@/api/pending'
import { getTenantState, mockId, resolveTenantFromKey } from '@/mocks/fixtures'

function tenantOr401(request: Request) {
  const resolved = resolveTenantFromKey(request.headers.get('authorization'))
  if (!resolved) return null
  return resolved.tenant
}

export const documentHandlers = [
  http.get('*/v1/documents', ({ request }) => {
    const tenant = tenantOr401(request)
    if (!tenant) return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing key', details: {} } }, { status: 401 })
    const state = getTenantState(tenant.slug)
    return HttpResponse.json(state.documents)
  }),

  http.get('*/v1/documents/:id', ({ request, params }) => {
    const tenant = tenantOr401(request)
    if (!tenant) return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing key', details: {} } }, { status: 401 })
    const state = getTenantState(tenant.slug)
    const doc = state.documents.find((d) => d.id === params.id)
    if (!doc) return HttpResponse.json({ error: { code: 'not_found', message: 'Document not found', details: {} } }, { status: 404 })
    return HttpResponse.json(doc)
  }),

  http.post('*/v1/documents', async ({ request }) => {
    const tenant = tenantOr401(request)
    if (!tenant) return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing key', details: {} } }, { status: 401 })
    const state = getTenantState(tenant.slug)

    const formData = await request.formData()
    const file = formData.get('file')
    // Duck-type rather than `instanceof File`: this handler runs in both
    // the browser (real MSW worker, browser's own `File`) and Node
    // (Vitest + msw/node, undici's `File` -- see src/test/setup.ts),
    // which are never `instanceof` each other even with the same shape.
    const isFileLike = (value: unknown): value is { name: string; size: number } =>
      typeof value === 'object' && value !== null && 'name' in value && 'size' in value
    const filename = isFileLike(file) ? file.name : 'upload.pdf'
    const size = isFileLike(file) ? file.size : 10_000

    const doc: DocumentSummary = {
      id: mockId('doc'),
      filename,
      status: 'uploaded',
      size_bytes: size,
      pages: null,
      chunk_count: null,
      error: null,
      created_at: new Date().toISOString(),
    }
    state.documents.unshift(doc)

    // Simulate async ingestion: uploaded -> processing -> ready, so the
    // Knowledge base screen's poll-while-processing behaviour has
    // something real to observe.
    setTimeout(() => {
      doc.status = 'processing'
    }, 600)
    setTimeout(() => {
      doc.status = 'ready'
      doc.pages = Math.max(1, Math.round(size / 30_000))
      doc.chunk_count = doc.pages * 6
    }, 2_400)

    return HttpResponse.json({ id: doc.id, filename: doc.filename, status: doc.status }, { status: 202 })
  }),

  http.delete('*/v1/documents/:id', ({ request, params }) => {
    const tenant = tenantOr401(request)
    if (!tenant) return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing key', details: {} } }, { status: 401 })
    const state = getTenantState(tenant.slug)
    const idx = state.documents.findIndex((d) => d.id === params.id)
    if (idx === -1) return HttpResponse.json({ error: { code: 'not_found', message: 'Document not found', details: {} } }, { status: 404 })
    state.documents.splice(idx, 1)
    return new HttpResponse(null, { status: 204 })
  }),
]
