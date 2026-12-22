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
internally (bypassing RLS by virtue of running as its owner), but exposes
only the four columns auth needs — never key names, hashes, or other
tenants' rows in bulk.

**Reason**: Keeps `BYPASSRLS` off the app role entirely (the real
isolation boundary), narrows the one necessary bypass to a single
read-only, minimal-surface function instead of a table-wide exemption, and
matches the Postgres-recommended pattern for "a lookup that must cross
RLS boundaries by design" (e.g. session/auth tables).

## D-002: Creating the first tenant / admin-only tenant creation

**Context**: `POST /v1/admin/tenants` must insert a row into `tenants`
(and nothing else) with no existing tenant context, and is gated by a
platform operator secret, not a tenant API key.

**Decision**: The endpoint requires `Authorization: Bearer
<PLATFORM_ADMIN_TOKEN>` (compared via `secrets.compare_digest` against an
env var, never persisted), and performs the insert through a
`SECURITY DEFINER` function `create_tenant(name, slug, plan)` owned by the
owner role, granted to the app role, which returns the new tenant row.
`api_keys` creation for that tenant then proceeds as a normal RLS-scoped
insert once `SET LOCAL app.tenant_id` is set to the newly-created id in
the same transaction.

**Reason**: Avoids ever disabling RLS or granting BYPASSRLS; narrows the
cross-tenant exception to tenant creation alone, which is inherently an
operation with no pre-existing tenant.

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
