from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "development"

    database_url: str = (
        "postgresql+asyncpg://supportdesk_app:supportdesk_app@localhost:5432/supportdesk"
    )
    database_owner_url: str = (
        "postgresql+asyncpg://supportdesk_owner:supportdesk_owner@localhost:5432/supportdesk"
    )

    redis_url: str = "redis://localhost:6379/0"

    platform_admin_token: str = "change-me-in-env"

    cors_origins: list[str] = ["http://localhost:5173"]

    # Phase 2: Fernet key (44-char urlsafe-base64, `Fernet.generate_key()`)
    # used to encrypt tool API secrets and webhook signing secrets at rest.
    # The dev default below is NOT secret -- it is only so a fresh clone
    # works without extra setup; every real deployment must override it.
    secrets_key: str = "UM61RW4rj7JYpfvIHWl7XFaRcQBhRDVkufTE6MYbMq8="

    # Hosts the OpenAPI tool importer may fetch a spec URL from even though
    # they resolve to a private/loopback IP (the mock-tenant services and
    # local dev all run on localhost/compose-internal hostnames). Any other
    # private-IP host is rejected as a basic SSRF guard -- see
    # app/services/tools/openapi_import.py.
    allowed_tool_import_hosts: list[str] = [
        "localhost",
        "127.0.0.1",
        "kapda-co-mock",
        "carefirst-clinic-mock",
        "quicklend-mock",
    ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
