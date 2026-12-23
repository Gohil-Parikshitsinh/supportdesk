"""Fernet encryption helpers for tool/webhook secrets at rest.

Never log, print, or return a plaintext value obtained from `decrypt()`
outside the one call site that needs it (the tool client's Bearer header,
or a freshly-generated webhook secret shown exactly once at creation).
"""

from functools import lru_cache

from cryptography.fernet import Fernet

from app.core.config import get_settings


@lru_cache
def _fernet() -> Fernet:
    return Fernet(get_settings().secrets_key.encode("utf-8"))


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt(ciphertext: str) -> str:
    return _fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")


def last_four(plaintext: str) -> str:
    return plaintext[-4:] if len(plaintext) >= 4 else plaintext
