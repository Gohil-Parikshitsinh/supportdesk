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


@lru_cache
def get_settings() -> Settings:
    return Settings()
