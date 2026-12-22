import type { RequestHandler, WebSocketHandler } from 'msw'

type MockHandler = RequestHandler | WebSocketHandler

import { mocksEnabledFor } from '@/lib/mockFlags'
import { configHandlers } from '@/mocks/handlers/config'
import { conversationHandlers } from '@/mocks/handlers/conversations'
import { documentHandlers } from '@/mocks/handlers/documents'
import { evalHandlers } from '@/mocks/handlers/eval'
import { handoffHandlers, handoffWsHandlers } from '@/mocks/handlers/handoffs'
import { phase0Handlers } from '@/mocks/handlers/phase0'
import { retrievalHandlers } from '@/mocks/handlers/retrieval'
import { toolsHandlers } from '@/mocks/handlers/tools'
import { usageHandlers } from '@/mocks/handlers/usage'
import { webhookHandlers } from '@/mocks/handlers/webhooks'

/** Only include a group's handlers if that group's mock flag is on --
 * lets `VITE_USE_MOCKS_CONFIG=false` etc. fall through to the real API
 * once a backend phase merges, independent of the others. */
export function buildHandlers(): MockHandler[] {
  const handlers: MockHandler[] = []
  if (mocksEnabledFor('PHASE0')) handlers.push(...phase0Handlers)
  if (mocksEnabledFor('RETRIEVAL')) handlers.push(...documentHandlers, ...retrievalHandlers)
  if (mocksEnabledFor('CONFIG')) handlers.push(...configHandlers)
  if (mocksEnabledFor('TOOLS')) handlers.push(...toolsHandlers)
  if (mocksEnabledFor('WEBHOOKS')) handlers.push(...webhookHandlers)
  if (mocksEnabledFor('CONVERSATIONS')) handlers.push(...conversationHandlers)
  if (mocksEnabledFor('USAGE')) handlers.push(...usageHandlers)
  if (mocksEnabledFor('HANDOFFS')) handlers.push(...handoffHandlers, ...handoffWsHandlers)
  if (mocksEnabledFor('EVAL')) handlers.push(...evalHandlers)
  return handlers
}

/** All handlers, for Vitest/Playwright where the point is to exercise
 * every screen against mocks regardless of env flags. */
export const allHandlers: MockHandler[] = [
  ...phase0Handlers,
  ...documentHandlers,
  ...retrievalHandlers,
  ...configHandlers,
  ...toolsHandlers,
  ...webhookHandlers,
  ...conversationHandlers,
  ...usageHandlers,
  ...handoffHandlers,
  ...handoffWsHandlers,
  ...evalHandlers,
]
