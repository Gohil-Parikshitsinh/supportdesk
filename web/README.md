# SupportDesk web

Vite + React + TypeScript (strict) frontend. See the repository root
`README.md` for setup. Commands (from this directory):

- `pnpm dev` -- dev server (proxies `/api` to the backend; set
  `VITE_API_BASE_URL` to point directly at a running `api/`)
- `pnpm build` -- typecheck (`tsc -b`) + production build
- `pnpm lint` -- oxlint
- `pnpm typecheck` -- `tsc -b` only
- `pnpm gen:api` -- regenerates `src/api/schema.d.ts` from
  `../api/openapi.json` (run `make gen-api` at the repo root first to
  refresh that file)

Phase 0 ships one page (`src/pages/HomePage.tsx`): live `/health`/`/ready`
status, and an API key field that calls `/v1/me` to show what the key
resolves to. Later phases add the actual product screens.
