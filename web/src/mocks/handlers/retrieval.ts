import { HttpResponse, http } from 'msw'

import type { RetrievalResult, RetrievalSearchRequest } from '@/api/pending'
import { getTenantState, resolveTenantFromKey } from '@/mocks/fixtures'

export const retrievalHandlers = [
  http.post('*/v1/retrieval/search', async ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing key', details: {} } }, { status: 401 })

    const body = (await request.json()) as RetrievalSearchRequest
    const state = getTenantState(resolved.tenant.slug)
    const readyDocs = state.documents.filter((d) => d.status === 'ready')

    if (!body.query.trim() || readyDocs.length === 0) {
      return HttpResponse.json({ results: [] })
    }

    const topK = body.top_k ?? 8
    const results: RetrievalResult[] = readyDocs.flatMap((doc, docIdx) =>
      Array.from({ length: Math.min(2, doc.chunk_count ?? 1) }, (_, chunkIdx) => {
        const rank = docIdx * 2 + chunkIdx + 1
        return {
          chunk_id: `${doc.id}_chunk_${chunkIdx}`,
          document_id: doc.id,
          filename: doc.filename,
          section: chunkIdx === 0 ? 'Overview' : 'Details',
          page: chunkIdx + 1,
          content: `"...${body.query}" appears relevant here: this section of ${doc.filename} covers related terms and conditions in detail, including thresholds, timelines, and exceptions that apply to this case...`,
          lexical_rank: rank,
          vector_rank: Math.max(1, rank - 1),
          rrf_score: Number((1 / (60 + rank)).toFixed(5)),
          rerank_score: Number((1 - rank * 0.08).toFixed(3)),
          citation: {
            chunk_id: `${doc.id}_chunk_${chunkIdx}`,
            document_id: doc.id,
            label: `[${rank}]`,
          },
        }
      }),
    )

    results.sort((a, b) => b.rrf_score - a.rrf_score)
    return HttpResponse.json({ results: results.slice(0, topK) })
  }),
]
