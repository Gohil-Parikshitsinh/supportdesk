import { setupWorker } from 'msw/browser'

import { buildHandlers } from '@/mocks/handlers'

export const worker = setupWorker(...buildHandlers())
