# Design Decisions

Each entry: context, decision, reason. Append-only; don't edit past entries.

## D-001: Auth lookup before tenant context exists

**Context**: `api_keys` has RLS enabled+forced, keyed on
`current_setting('app.tenant_id')`. Authentication must map an incoming
key's hash to a `tenant_id` *before* that setting exists for the
connection/transaction.

**Decision**: Add a `SECURITY DEFINER` SQL function
`resolve_api_key(key_hash text) RETURNS TABLE(tenant_id uuid, scopes text[],
revoked_at timestamptz, key_id uuid)`, owned by the migration/owner role,
with `EXECUTE` granted only to the app role. It performs the lookup
internally, but exposes only the four columns auth needs — never key
names, hashes, or other tenants' rows in bulk.

Because `api_keys` has `FORCE ROW LEVEL SECURITY` (which, unlike plain
`ENABLE`, applies policies to the table owner too — see
`docs/ARCHITECTURE.md`), the owner role itself needs `BYPASSRLS` for this
`SECURITY DEFINER` function to see rows across tenants; a `SET LOCAL
row_security = off` inside the function would not work, since that GUC
makes an RLS-restricted query *error*, not bypass, for anyone who isn't
already exempt from RLS. `supportdesk_owner` is granted `BYPASSRLS`
precisely so this one function can work; it is never used to serve a
request directly.

**Reason**: Keeps `BYPASSRLS` off the app role entirely (the real
isolation boundary enforced per-request). The owner role's elevated
privilege is narrowed in practice to this single read-only,
minimal-surface function, instead of exposing `api_keys` wholesale or
disabling `FORCE` on it.

## D-002: Creating the first tenant / admin-only tenant creation

**Context**: `POST /v1/admin/tenants` must insert a row into `tenants`
(and nothing else) with no existing tenant context, and is gated by a
platform operator secret, not a tenant API key.

**Decision**: The endpoint requires `Authorization: Bearer
<PLATFORM_ADMIN_TOKEN>` (compared via `secrets.compare_digest` against an
env var, never persisted). `tenants` itself carries no `tenant_id` column
and has no RLS policy (it is the root entity, not tenant-owned), so the
app role can insert a row into it with no special function needed. The
handler then runs `SET LOCAL app.tenant_id` to the newly-created tenant's
id, in the same transaction, before any further RLS-scoped writes (e.g. an
initial `api_keys` row for that tenant), so those satisfy the normal
`WITH CHECK` policy as an ordinary app-role insert.

**Reason**: No cross-tenant read/write ever happens here — there is
nothing to bypass. This is simpler than a `SECURITY DEFINER` function
(unlike D-001, where auth must look up an *existing* key without knowing
its tenant yet) and keeps the admin-tenants endpoint's privileges
identical to any other app-role request.

## D-003: API key format and hashing

**Context**: Two key classes are needed: full-access admin/server keys and
limited-scope public widget keys, both stored only as hashes.

**Decision**: Admin keys are generated as `sd_live_<32 random url-safe
chars>`, widget keys as `sd_pub_<32 random url-safe chars>`. Only
`key_prefix` (first 12 chars, e.g. `sd_live_abcd`) and `sha256(full key)`
are stored; the full key is returned once in the creation response body
and never logged or persisted elsewhere. Scopes: admin keys default to
`["admin"]`; widget keys to `["widget"]`. Endpoints declare a required
scope; `admin` scope is required for `/v1/admin/*` and `/v1/api-keys`
management, `widget` or `admin` for customer-facing endpoints added in
later phases.

**Reason**: Prefix lets operators recognize/audit keys in logs safely
without reconstructing the secret; SHA-256 is sufficient (keys are long,
random, high-entropy secrets, not low-entropy user passwords, so no need
for bcrypt/argon2 slow hashing which would only add latency).

## D-004: Docker image registry for Postgres/Redis in this environment

**Context**: This session's network allowlist permits `registry-1.docker.io`,
but pulling `postgres:16-alpine`, `pgvector/pgvector:pg16`, and
`redis:7-alpine` from it directly returned HTTP 429 (Docker Hub anonymous
pull rate limiting), independent of the agent proxy. The ECR Public
Gallery (`public.ecr.aws`) resolved manifests but its blob storage redirects
to `*.cloudfront.net`, which is not allowlisted.

**Decision**: Use `mirror.gcr.io/<image>` (Google's public Docker Hub
read-through cache, e.g. `mirror.gcr.io/library/postgres:16-alpine`,
`mirror.gcr.io/pgvector/pgvector:pg16`, `mirror.gcr.io/library/redis:7-alpine`)
in `docker-compose.yml` and in CI service containers, instead of bare
Docker Hub references.

**Reason**: `mirror.gcr.io` is a well-known, widely-used alternative
(recommended by Google specifically for Docker Hub rate-limit avoidance)
and resolved successfully in this environment without any proxy or
network-policy changes.
