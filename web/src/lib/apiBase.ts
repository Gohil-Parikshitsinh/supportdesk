/**
 * Resolves the HTTP base URL used for API requests.
 *
 * Two distinct real scenarios both leave `VITE_API_BASE_URL` falsy:
 *  - *unset* (no `.env`/build-arg override at all) -- the local-dev
 *    default, matching `web/Dockerfile`'s `ARG VITE_API_BASE_URL=
 *    http://localhost:8000` and `docker-compose.yml`'s dev override, so
 *    this case keeps falling back to `http://localhost:8000` as before.
 *  - *explicitly empty* (`docker-compose.prod.yml` sets
 *    `VITE_API_BASE_URL: ""` on purpose, for same-origin deployments
 *    where the built frontend is served behind the same host/reverse-
 *    proxy as the API) -- callers previously did
 *    `import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'`,
 *    which only catches `null`/`undefined`, not `''`: the empty string
 *    fell straight through to `new URL(path, '')`, which throws
 *    (`TypeError: Invalid URL`) instead of resolving against the page's
 *    own origin, which is exactly what a same-origin deployment needs.
 *
 * W4C-001 (see docs/DECISIONS.md): keep the unset case defaulting to
 * `http://localhost:8000`, and resolve only the explicitly-empty case
 * against `window.location.origin` (falling back to `http://localhost:8000`
 * only when there's no `window` to ask, e.g. non-browser contexts).
 */
export function resolveApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL
  if (configured === undefined || configured === null) return 'http://localhost:8000'
  if (configured !== '') return configured
  if (typeof window !== 'undefined' && window.location?.origin) {
    return window.location.origin
  }
  return 'http://localhost:8000'
}

/**
 * Same as {@link resolveApiBaseUrl}, as a `ws:`/`wss:` URL. The scheme is
 * derived from the resolved HTTP base's own protocol (`http:` -> `ws:`,
 * `https:` -> `wss:`) rather than hardcoded, so it tracks whatever scheme
 * the page -- or an explicit absolute `VITE_API_BASE_URL` -- actually uses.
 */
export function resolveWsBaseUrl(): string {
  return resolveApiBaseUrl().replace(/^http/, 'ws')
}
