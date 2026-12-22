import { HttpResponse, http } from 'msw'
import { LineCounter, parseDocument } from 'yaml'

import type { ConfigCreateRequest, ConfigValidateRequest, ConfigValidationError } from '@/api/pending'
import { getTenantState, resolveTenantFromKey } from '@/mocks/fixtures'

const REQUIRED_KEYS = ['tenant', 'tone', 'refund', 'escalation', 'permitted_actions'] as const

/** Lightweight stand-in for the real `/v1/config/validate` endpoint:
 * real YAML parsing (via `yaml`) for syntax errors with accurate line
 * numbers, plus a handful of semantic checks a policy config actually
 * needs. Not a full schema validator -- good enough to exercise Monaco's
 * marker mapping and the save/activate flow against realistic errors. */
export function validateConfigYaml(yamlText: string): { valid: boolean; errors: ConfigValidationError[]; warnings: ConfigValidationError[] } {
  const lineCounter = new LineCounter()
  const doc = parseDocument(yamlText, { lineCounter, keepSourceTokens: true })

  const errors: ConfigValidationError[] = []
  const warnings: ConfigValidationError[] = []

  for (const err of doc.errors) {
    const pos = lineCounter.linePos(err.pos[0])
    errors.push({ path: '$', line: pos.line, message: err.message })
  }
  for (const warn of doc.warnings) {
    const pos = lineCounter.linePos(warn.pos[0])
    warnings.push({ path: '$', line: pos.line, message: warn.message })
  }

  if (errors.length === 0) {
    const root = doc.toJS() as Record<string, unknown> | null
    if (!root || typeof root !== 'object') {
      errors.push({ path: '$', line: 1, message: 'Config must be a YAML mapping at the top level.' })
    } else {
      for (const key of REQUIRED_KEYS) {
        if (!(key in root)) {
          errors.push({ path: `$.${key}`, line: 1, message: `Missing required key: "${key}"` })
        }
      }
      const refund = root.refund as Record<string, unknown> | undefined
      if (refund && typeof refund.max_amount_usd !== 'undefined' && typeof refund.max_amount_usd !== 'number') {
        const lineOfKey = findLine(yamlText, 'max_amount_usd')
        errors.push({ path: '$.refund.max_amount_usd', line: lineOfKey, message: 'refund.max_amount_usd must be a number.' })
      }
      if (root.permitted_actions && !Array.isArray(root.permitted_actions)) {
        const lineOfKey = findLine(yamlText, 'permitted_actions')
        errors.push({ path: '$.permitted_actions', line: lineOfKey, message: 'permitted_actions must be a list.' })
      }
      if (!refund?.requires_receipt && refund && typeof refund.max_amount_usd === 'number' && refund.max_amount_usd > 0) {
        const lineOfKey = findLine(yamlText, 'max_amount_usd')
        warnings.push({
          path: '$.refund.requires_receipt',
          line: lineOfKey,
          message: 'Auto-approving refunds without requiring a receipt is unusual -- confirm this is intentional.',
        })
      }
    }
  }

  return { valid: errors.length === 0, errors, warnings }
}

function findLine(text: string, needle: string): number {
  const lines = text.split('\n')
  const idx = lines.findIndex((l) => l.includes(needle))
  return idx === -1 ? 1 : idx + 1
}

function unauthorized() {
  return HttpResponse.json({ error: { code: 'unauthorized', message: 'Missing key', details: {} } }, { status: 401 })
}

export const configHandlers = [
  http.post('*/v1/config/validate', async ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as ConfigValidateRequest
    return HttpResponse.json(validateConfigYaml(body.yaml_text))
  }),

  http.get('*/v1/config', ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const state = getTenantState(resolved.tenant.slug)
    const active = [...state.configVersions].reverse().find((v) => v.activated_at) ?? state.configVersions[state.configVersions.length - 1]
    if (!active) return HttpResponse.json({ error: { code: 'not_found', message: 'No config yet', details: {} } }, { status: 404 })
    return HttpResponse.json({ version: active.version, yaml_text: active.yaml_text, activated_at: active.activated_at })
  }),

  http.post('*/v1/config', async ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const body = (await request.json()) as ConfigCreateRequest
    const state = getTenantState(resolved.tenant.slug)
    const nextVersion = Math.max(0, ...state.configVersions.map((v) => v.version)) + 1
    const created = {
      version: nextVersion,
      yaml_text: body.yaml_text,
      created_at: new Date().toISOString(),
      activated_at: null,
      note: body.note ?? null,
    }
    state.configVersions.push(created)
    return HttpResponse.json(created, { status: 201 })
  }),

  http.get('*/v1/config/versions', ({ request }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const state = getTenantState(resolved.tenant.slug)
    return HttpResponse.json([...state.configVersions].sort((a, b) => b.version - a.version))
  }),

  http.get('*/v1/config/versions/:version', ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const state = getTenantState(resolved.tenant.slug)
    const version = state.configVersions.find((v) => String(v.version) === params.version)
    if (!version) return HttpResponse.json({ error: { code: 'not_found', message: 'Version not found', details: {} } }, { status: 404 })
    return HttpResponse.json(version)
  }),

  http.post('*/v1/config/versions/:version/activate', ({ request, params }) => {
    const resolved = resolveTenantFromKey(request.headers.get('authorization'))
    if (!resolved) return unauthorized()
    const state = getTenantState(resolved.tenant.slug)
    const version = state.configVersions.find((v) => String(v.version) === params.version)
    if (!version) return HttpResponse.json({ error: { code: 'not_found', message: 'Version not found', details: {} } }, { status: 404 })
    version.activated_at = new Date().toISOString()
    return HttpResponse.json(version)
  }),
]
