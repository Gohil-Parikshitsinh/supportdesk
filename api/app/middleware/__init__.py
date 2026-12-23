"""Phase 7: app-hardening ASGI middleware.

Each module here is self-contained (reads its own env vars directly
rather than extending `app.core.config.Settings`, and only ever imports
frozen, already-public helpers like `app.core.security.hash_api_key` or
`app.core.redis.get_redis`) so this phase's file area stays limited to
new files under this package plus the one-line `app.add_middleware(...)`
registrations in `app/main.py` -- see docs/DECISIONS.md P7-004.
"""
