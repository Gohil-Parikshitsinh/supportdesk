import { setupServer } from 'msw/node'

import { allHandlers } from '@/mocks/handlers'

/** Used by Vitest (component/hook tests) -- always runs every handler
 * group so individual tests don't need env flags set. */
export const server = setupServer(...allHandlers)
