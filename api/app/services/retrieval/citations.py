"""Citations: turns a retrieved chunk into both a human-readable label
("Refund Policy §3.2, p.4") and the structured citation object stored in
`messages.citations` (`{chunk_id, document_id, label}` -- see
docs/CONTRACTS.md "Phase 1: citation shape").
"""

import re
import uuid
from dataclasses import dataclass

_LEADING_NUMBER_RE = re.compile(r"^([\d]+(?:\.[\d]+)*)\.?\s*(.*)$")
_SECTION_SEP = " > "


@dataclass(frozen=True)
class Citation:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    label: str


def title_from_filename(filename: str) -> str:
    """"refund-policy.pdf" -> "Refund Policy". Documents have no separate
    "title" field (Phase 0's `documents.filename` is the only name we
    have), so the citation's document title is always derived from it.
    """
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    words = re.split(r"[-_\s]+", stem.strip())
    return " ".join(w.capitalize() if w.islower() or w.isupper() else w for w in words if w)


def format_citation(
    *,
    filename: str,
    section: str | None,
    page: int | None,
) -> str:
    """"Refund Policy §3.2, p.4" / "Loan Terms §5.2, p.4" / falls back to
    the plain heading text if it has no leading section number, and omits
    the page suffix entirely when there is none (non-paginated formats).
    """
    title = title_from_filename(filename)
    parts = [title]

    if section:
        leaf = section.split(_SECTION_SEP)[-1].strip()
        match = _LEADING_NUMBER_RE.match(leaf)
        if match and match.group(1):
            parts[0] = f"{title} §{match.group(1)}"
        else:
            parts[0] = f"{title} — {leaf}"

    label = parts[0]
    if page is not None:
        label = f"{label}, p.{page}"
    return label


def citation_for(
    *,
    chunk_id: uuid.UUID,
    document_id: uuid.UUID,
    filename: str,
    section: str | None,
    page: int | None,
) -> Citation:
    return Citation(
        chunk_id=chunk_id,
        document_id=document_id,
        label=format_citation(filename=filename, section=section, page=page),
    )
