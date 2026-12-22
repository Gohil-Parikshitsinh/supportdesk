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
  /** Phase 6 hasn't merged into `integration` yet -- always mocked
   * regardless of `VITE_USE_MOCKS` until it does (there is no real
   * endpoint to fall back to). See docs/DESIGN.md PENDING items. */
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
  // Phase 6 (eval) has no real endpoint on `integration` yet -- stay
  // mocked by default even with the master switch off, same as every
  // other not-yet-merged phase was before it merged.
  if (group === 'EVAL') return true
  return mocksEnabled()
}
