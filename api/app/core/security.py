import hashlib
import secrets

ADMIN_KEY_PREFIX = "sd_live_"
WIDGET_KEY_PREFIX = "sd_pub_"

ADMIN_SCOPE = "admin"
WIDGET_SCOPE = "widget"

_SECRET_CHARS = 32


def generate_api_key(*, admin: bool) -> str:
    prefix = ADMIN_KEY_PREFIX if admin else WIDGET_KEY_PREFIX
    return prefix + secrets.token_urlsafe(_SECRET_CHARS)


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def key_display_prefix(raw_key: str) -> str:
    """First 12 chars, safe to store/log/display for operator recognition."""
    return raw_key[:12]


def default_scopes_for_key(raw_key: str) -> list[str]:
    return [ADMIN_SCOPE] if raw_key.startswith(ADMIN_KEY_PREFIX) else [WIDGET_SCOPE]
