"""Pure unit tests for app/services/webhooks/signing.py."""

import time

from app.services.webhooks.signing import build_signature_header, verify_signature

SECRET = "a-test-signing-secret"


def test_valid_signature_verifies() -> None:
    body = b'{"event": "ping"}'
    header = build_signature_header(SECRET, body)
    assert verify_signature(SECRET, header, body)


def test_wrong_secret_fails() -> None:
    body = b'{"event": "ping"}'
    header = build_signature_header(SECRET, body)
    assert not verify_signature("a-different-secret", header, body)


def test_tampered_body_fails() -> None:
    body = b'{"event": "ping"}'
    header = build_signature_header(SECRET, body)
    assert not verify_signature(SECRET, header, b'{"event": "tampered"}')


def test_stale_timestamp_is_rejected_as_a_replay() -> None:
    body = b'{"event": "ping"}'
    old_timestamp = int(time.time()) - 400  # older than the 300s default tolerance
    header = build_signature_header(SECRET, body, timestamp=old_timestamp)
    assert not verify_signature(SECRET, header, body)


def test_malformed_header_is_rejected() -> None:
    body = b"{}"
    assert not verify_signature(SECRET, "not-a-valid-header", body)
    assert not verify_signature(SECRET, "t=notanumber,v1=deadbeef", body)
