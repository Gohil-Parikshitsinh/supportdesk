"""DB-backed config service: versioning, activation/rollback, and the
Redis-cached `get_active_config` the Phase 4 policy validator will call.
"""

import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis
from app.models.audit_log import AuditLog
from app.models.tenant_config import TenantConfig
from app.models.tool import Tool
from app.services.config.validator import ValidationOutcome, validate_yaml

CACHE_KEY_PREFIX = "supportdesk:tenant_config:active:"
CACHE_TTL_SECONDS = 300


class ConfigValidationError(Exception):
    def __init__(self, outcome: ValidationOutcome) -> None:
        self.outcome = outcome
        super().__init__("Config YAML failed validation")


@dataclass
class ActiveConfig:
    """Lightweight, Redis-cacheable view of the active tenant_configs row.
    Deliberately not the SQLAlchemy model -- the cached path never touches
    the DB, so it can't return a live ORM instance."""

    id: str
    tenant_id: str
    version: int
    yaml_text: str
    parsed: dict[str, Any]


async def _known_tool_names(session: AsyncSession) -> set[str]:
    """Tool names visible to the caller's tenant. Relies on RLS alone (no
    explicit tenant_id filter) -- consistent with the rest of this
    codebase's services (see app/services/api_keys.py)."""
    result = await session.execute(select(Tool.name))
    return set(result.scalars().all())


async def validate_config(session: AsyncSession, yaml_text: str) -> ValidationOutcome:
    known_tools = await _known_tool_names(session)
    return validate_yaml(yaml_text, known_tool_names=known_tools)


async def _write_audit(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor: str,
    action: str,
    target: str,
    diff: dict[str, Any],
) -> None:
    session.add(AuditLog(tenant_id=tenant_id, actor=actor, action=action, target=target, diff=diff))
    await session.flush()


async def _next_version(session: AsyncSession) -> int:
    result = await session.execute(
        select(TenantConfig.version).order_by(TenantConfig.version.desc())
    )
    latest = result.scalars().first()
    return (latest or 0) + 1


async def create_config_version(
    session: AsyncSession, *, tenant_id: uuid.UUID, yaml_text: str, actor: str
) -> TenantConfig:
    """Validates and stores a new (inactive) version. Raises
    ConfigValidationError -- not a bare ValueError -- so the router can
    report the same {errors, warnings} shape POST /v1/config/validate
    does, instead of a generic 400."""
    outcome = await validate_config(session, yaml_text)
    if not outcome.valid:
        raise ConfigValidationError(outcome)

    version = await _next_version(session)
    config = TenantConfig(
        tenant_id=tenant_id,
        version=version,
        yaml_text=yaml_text,
        parsed=outcome.parsed or {},
        is_active=False,
        created_by=actor,
    )
    session.add(config)
    await session.flush()

    await _write_audit(
        session,
        tenant_id=tenant_id,
        actor=actor,
        action="config.create",
        target=f"tenant_configs:{config.id}",
        diff={"version": version, "warnings": [w.__dict__ for w in outcome.warnings]},
    )
    return config


async def list_config_versions(session: AsyncSession) -> list[TenantConfig]:
    result = await session.execute(select(TenantConfig).order_by(TenantConfig.version.desc()))
    return list(result.scalars().all())


async def get_config_version(session: AsyncSession, version: int) -> TenantConfig | None:
    result = await session.execute(select(TenantConfig).where(TenantConfig.version == version))
    return result.scalar_one_or_none()


async def get_active_config_row(session: AsyncSession) -> TenantConfig | None:
    result = await session.execute(select(TenantConfig).where(TenantConfig.is_active.is_(True)))
    return result.scalar_one_or_none()


def _cache_key(tenant_id: uuid.UUID) -> str:
    return f"{CACHE_KEY_PREFIX}{tenant_id}"


async def invalidate_active_config_cache(tenant_id: uuid.UUID) -> None:
    await get_redis().delete(_cache_key(tenant_id))


async def get_active_config(session: AsyncSession, tenant_id: uuid.UUID) -> ActiveConfig | None:
    """Cached in Redis, invalidated on activate (see `activate_version`
    below). The cache key embeds tenant_id because Redis has no RLS of its
    own -- unlike a DB query, a wrong/stale key here would actually leak
    another tenant's config, so every caller must pass its own
    authenticated tenant_id, never a value taken from request input."""
    redis = get_redis()
    cached = await redis.get(_cache_key(tenant_id))
    if cached is not None:
        data = json.loads(cached)
        return ActiveConfig(**data)

    row = await get_active_config_row(session)
    if row is None:
        return None

    active = ActiveConfig(
        id=str(row.id),
        tenant_id=str(row.tenant_id),
        version=row.version,
        yaml_text=row.yaml_text,
        parsed=row.parsed,
    )
    await redis.set(
        _cache_key(tenant_id), json.dumps(active.__dict__), ex=CACHE_TTL_SECONDS
    )
    return active


async def activate_version(
    session: AsyncSession, *, tenant_id: uuid.UUID, version: int, actor: str
) -> TenantConfig | None:
    """Activates `version`, deactivating whatever was active before (if
    anything) -- "rollback" is just calling this with an older version
    number. Enforces "exactly one active version" by setting every row to
    inactive first, then the target to active, both inside one
    transaction, so the DB's partial unique index
    (uq_tenant_configs_one_active_per_tenant) is never violated mid-way."""
    target = await get_config_version(session, version)
    if target is None:
        return None

    previous = await get_active_config_row(session)
    previous_version = previous.version if previous is not None else None

    await session.execute(update(TenantConfig).values(is_active=False))
    target.is_active = True
    await session.flush()

    await invalidate_active_config_cache(tenant_id)

    await _write_audit(
        session,
        tenant_id=tenant_id,
        actor=actor,
        action="config.activate",
        target=f"tenant_configs:{target.id}",
        diff={"activated_version": version, "previous_active_version": previous_version},
    )
    return target
