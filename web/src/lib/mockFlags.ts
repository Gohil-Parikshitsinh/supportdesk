/**
 * Per-group mock switches. `VITE_USE_MOCKS` is the master switch; each
 * group can be overridden independently with `VITE_USE_MOCKS_<GROUP>` so
 * Phase 1/2/4/5 backends can be flipped on one at a time as they merge,
 * without waiting for the others. See docs/DECISIONS.md P3-007.
 */
export type MockGroup =
  | 'PHASE0'
  | 'RETRIEVAL'
  | 'CONFIG'
  | 'TOOLS'
  | 'WEBHOOKS'
  | 'CONVERSATIONS'
  | 'USAGE'
  | 'HANDOFFS'
  | 'EVAL'

function readFlag(name: string): string | undefined {
  return (import.meta.env as Record<string, string | undefined>)[name]
}

export function mocksEnabled(): boolean {
  return readFlag('VITE_USE_MOCKS') === 'true'
}

export function mocksEnabledFor(group: MockGroup): boolean {
  const override = readFlag(`VITE_USE_MOCKS_${group}`)
  if (override === 'true') return true
  if (override === 'false') return false
  return mocksEnabled()
}
