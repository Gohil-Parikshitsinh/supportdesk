from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.errors import (
    AppError,
    app_error_handler,
    http_exception_handler,
    validation_exception_handler,
)
from app.routers import (
    admin,
    api_keys,
    chat,
    config,
    conversations,
    documents,
    health,
    me,
    retrieval,
    tools,
    webhooks,
)

settings = get_settings()

app = FastAPI(
    title="SupportDesk API",
    version="0.1.0",
    description="Multi-tenant AI customer-support agent SaaS -- Phase 0 (Foundation).",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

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
