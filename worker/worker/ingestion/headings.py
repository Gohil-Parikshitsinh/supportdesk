"""Shared heading-path tracking used by every format parser: maintains
the "nearest heading path" (e.g. "5. Fees > 5.2 Late payment fees")
chunks carry in `section`, so citations can show "...§5.2, p.4" (see
api/app/services/retrieval/citations.py).

Numbered-section detection (`detect_numbered_heading`) is the common
fallback for formats with no native heading markup (PDF, .txt) and the
seed documents are written with numbered sections precisely so this
works reliably -- see docs/ARCHITECTURE.md "Phase 1: Retrieval".
"""

import re

_NUMBERED_RE = re.compile(r"^(\d+(?:\.\d+){0,3})[.)]?\s+(\S.*)$")
_MAX_HEADING_WORDS = 15
_MAX_HEADING_CHARS = 200


def detect_numbered_heading(line: str) -> tuple[int, str] | None:
    """Detects lines like "3.2 International returns" or "5. Fees".
    Returns (level, full_heading_text) or None. Deliberately
    conservative (short lines only) to avoid false positives on body
    text that happens to start with a number (prices, dates, ...).
    """
    stripped = line.strip()
    if not stripped or len(stripped) > _MAX_HEADING_CHARS:
        return None
    match = _NUMBERED_RE.match(stripped)
    if not match:
        return None
    if len(stripped.split()) > _MAX_HEADING_WORDS:
        return None
    number = match.group(1)
    level = number.count(".") + 1
    return level, stripped


def detect_markdown_heading(line: str) -> tuple[int, str] | None:
    stripped = line.strip()
    if not stripped.startswith("#"):
        return None
    level = len(stripped) - len(stripped.lstrip("#"))
    title = stripped[level:].strip()
    if not title:
        return None
    return min(level, 6), title


class HeadingStack:
    """Tracks the current heading path as a stack of (level, title),
    popping anything at the same or deeper level when a new heading
    comes in (so "3." then "3.2" then "4." correctly resets to just
    "4.", not "3. > 4.")."""

    def __init__(self) -> None:
        self._stack: list[tuple[int, str]] = []

    def push(self, level: int, title: str) -> None:
        while self._stack and self._stack[-1][0] >= level:
            self._stack.pop()
        self._stack.append((level, title))

    def path(self) -> str | None:
        if not self._stack:
            return None
        return " > ".join(title for _, title in self._stack)
