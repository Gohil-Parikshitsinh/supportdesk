import path from 'node:path'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },
  // Phase 3 (P3-011, see docs/DECISIONS.md): the Phase 0 scaffold's dev
  // proxy rule for `/api` was dead code -- every request goes straight to
  // the absolute `VITE_API_BASE_URL` (see src/api/client.ts), never a
  // relative `/api/...` path -- and it actively broke this phase's own
  // `/api-keys` client route: Vite's proxy path matching is a plain
  // string-prefix match, so `/api` matched `/api-keys` too and silently
  // forwarded that page load to the (often not-running) backend,
  // producing a blank page/502 instead of the API keys screen. Removed.
})
