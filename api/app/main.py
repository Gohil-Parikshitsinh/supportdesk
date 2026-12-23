import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app.agent.checkpointer import ensure_checkpointer_schema
from app.core.config import get_settings
from app.core.errors import (
    AppError,
    app_error_handler,
    http_exception_handler,
    validation_exception_handler,
)
from app.middleware.body_limit import BodySizeLimitMiddleware
from app.middleware.rate_limit import RateLimitMiddleware
from app.middleware.request_id import RequestIDLogFilter, RequestIDMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.routers import (
    admin,
    api_keys,
    chat,
    config,
    conversations,
    documents,
    eval_runs,
    handoffs,
    health,
    me,
    retrieval,
    tools,
    usage,
    webhooks,
)

settings = get_settings()

# Phase 7: attach request_id to every log record project-wide (see
# app/middleware/request_id.py) -- one filter on the root logger, no
# per-module logging changes needed.
logging.getLogger().addFilter(RequestIDLogFilter())


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # Runs once, before this process ever accepts a request -- not
    # lazily on first chat turn. `AsyncPostgresSaver.setup()` runs a
    # `CREATE INDEX CONCURRENTLY`, which waits for every *other*
    # already-open transaction in the database to finish; running it
    # from inside a request would wait on that same request's own
    # still-open `get_db()` transaction, deadlocking forever. See
    # docs/DECISIONS.md P4-003/P4-009. `tests/conftest.py`'s `client`
    # fixture builds the ASGI app without running this lifespan, so the
    # test suite instead warms this via its own session-scoped fixture,
    # before any test can open a transaction (see docs/DECISIONS.md
    # P4-010) -- idempotent either way (`_schema_ready` is checked
    # first).
    await ensure_checkpointer_schema()
    yield


app = FastAPI(
    title="SupportDesk API",
    version="0.1.0",
    description="Multi-tenant AI customer-support agent SaaS -- Phase 0 (Foundation).",
    lifespan=_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Phase 7 hardening middleware -- see app/middleware/. Starlette's stack
# wraps in reverse add order, so the last one added here (RequestID) ends
# up outermost (every response, including a 413/429/500, gets an ID and
# the security headers; rate limiting and the body-size cap run before
# CORS/routing so an over-limit or over-budget request never reaches the
# app at all).
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestIDMiddleware)

# AppError is itself an HTTPException subclass, so it must be registered
# first/more-specifically -- FastAPI dispatches on the most specific
# matching handler, but registering both keeps intent explicit.
app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)

app.include_router(health.router)
app.include_router(admin.router)
app.include_router(api_keys.router)
app.include_router(me.router)
app.include_router(config.router)
app.include_router(tools.router)
app.include_router(webhooks.router)
app.include_router(documents.router)
app.include_router(retrieval.router)
app.include_router(chat.router)
app.include_router(conversations.router)
app.include_router(handoffs.router)
app.include_router(usage.router)
app.include_router(eval_runs.router)
