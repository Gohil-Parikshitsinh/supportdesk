"""Format parsers: PDF (PyMuPDF, keeps page numbers), DOCX (python-docx,
uses paragraph "Heading N" styles), HTML (BeautifulSoup, uses h1-h6), and
plain .md/.txt (shared line-based parser; markdown also understands
"#"-headings). Every parser returns the same `ParsedParagraph` stream in
reading order, tagged with the nearest heading path and page number
(PDF only -- the other formats have no native pagination).

Guardrail: a corrupt file or unsupported type must never crash the
worker -- `parse_document` always raises either `UnsupportedFileTypeError`
(unknown mime type) or `ParsingError` (anything else going wrong while
parsing), both of which the ingestion pipeline turns into a `failed`
document status with a readable message, never an unhandled exception.
"""

import io
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

import pymupdf
from bs4 import BeautifulSoup
from docx import Document as DocxDocument

from worker.ingestion.headings import HeadingStack, detect_markdown_heading, detect_numbered_heading


@dataclass(frozen=True)
class ParsedParagraph:
    text: str
    page: int | None
    section: str | None


class UnsupportedFileTypeError(Exception):
    """Permanent failure: the mime type isn't one Phase 1 supports."""


class ParsingError(Exception):
    """Permanent failure: the file claims to be a supported type but
    couldn't actually be parsed (corrupt/malformed)."""


def _flush_buffer(
    buffer: list[str], *, page: int | None, section: str | None, out: list[ParsedParagraph]
) -> None:
    if not buffer:
        return
    text = " ".join(buffer).strip()
    if text:
        out.append(ParsedParagraph(text=text, page=page, section=section))
    buffer.clear()


def _paragraphs_from_lines(
    lines: Iterable[tuple[str, int | None]],
    *,
    markdown: bool,
) -> list[ParsedParagraph]:
    """Shared blank-line-separated paragraph builder for line-oriented
    formats (PDF text extraction, .md/.txt) -- a heading line flushes the
    current paragraph buffer and updates the heading stack; a blank line
    flushes it as a paragraph break; any other line is appended to the
    buffer (never split mid-sentence: whole lines/paragraphs are kept
    together, and chunking -- not parsing -- is what enforces the
    ~500-token/sentence-safe window).
    """
    out: list[ParsedParagraph] = []
    stack = HeadingStack()
    buffer: list[str] = []
    buffer_page: int | None = None

    for raw_line, page in lines:
        line = raw_line.rstrip("\n")
        stripped = line.strip()

        heading = detect_markdown_heading(line) if markdown else None
        if heading is None:
            heading = detect_numbered_heading(line)

        if heading is not None:
            _flush_buffer(buffer, page=buffer_page, section=stack.path(), out=out)
            buffer_page = None
            level, title = heading
            stack.push(level, title)
            continue

        if not stripped:
            _flush_buffer(buffer, page=buffer_page, section=stack.path(), out=out)
            buffer_page = None
            continue

        if not buffer:
            buffer_page = page
        buffer.append(stripped)

    _flush_buffer(buffer, page=buffer_page, section=stack.path(), out=out)
    return out


def _parse_pdf(data: bytes) -> list[ParsedParagraph]:
    lines: list[tuple[str, int | None]] = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:  # type: ignore[no-untyped-call]
        for page_index, page in enumerate(doc, start=1):
            text = page.get_text("text")
            for line in text.splitlines():
                lines.append((line, page_index))
    return _paragraphs_from_lines(lines, markdown=False)


_HEADING_STYLE_LEVEL = re.compile(r"heading\s*(\d)?", re.IGNORECASE)


def _docx_heading_level(style_name: str) -> int | None:
    match = _HEADING_STYLE_LEVEL.match(style_name.strip())
    if not match:
        return None
    return int(match.group(1)) if match.group(1) else 1


def _parse_docx(data: bytes) -> list[ParsedParagraph]:
    out: list[ParsedParagraph] = []
    stack = HeadingStack()
    doc = DocxDocument(io.BytesIO(data))

    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue

        style_name = paragraph.style.name if paragraph.style is not None else ""
        level = _docx_heading_level(style_name)
        heading = (level, text) if level is not None else detect_numbered_heading(text)

        if heading is not None:
            stack.push(heading[0], heading[1])
            continue

        out.append(ParsedParagraph(text=text, page=None, section=stack.path()))

    return out


_HEADING_TAGS = {f"h{i}": i for i in range(1, 7)}


def _parse_html(data: bytes) -> list[ParsedParagraph]:
    out: list[ParsedParagraph] = []
    stack = HeadingStack()
    soup = BeautifulSoup(data, "lxml")

    for tag in soup.find_all(list(_HEADING_TAGS) + ["p", "li"]):
        text = tag.get_text(separator=" ", strip=True)
        if not text:
            continue
        level = _HEADING_TAGS.get(tag.name)
        if level is not None:
            stack.push(level, text)
            continue
        out.append(ParsedParagraph(text=text, page=None, section=stack.path()))

    return out


def _parse_text(data: bytes, *, markdown: bool) -> list[ParsedParagraph]:
    text = data.decode("utf-8")
    lines = [(line, None) for line in text.splitlines()]
    return _paragraphs_from_lines(lines, markdown=markdown)


_PARSERS: dict[str, Callable[[bytes], list[ParsedParagraph]]] = {
    "application/pdf": _parse_pdf,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": _parse_docx,
    "text/html": _parse_html,
    "text/markdown": lambda data: _parse_text(data, markdown=True),
    "text/plain": lambda data: _parse_text(data, markdown=False),
}


def parse_document(data: bytes, mime_type: str) -> list[ParsedParagraph]:
    parser = _PARSERS.get(mime_type)
    if parser is None:
        raise UnsupportedFileTypeError(f"Unsupported mime type: {mime_type}")
    try:
        return parser(data)
    except (UnsupportedFileTypeError, ParsingError):
        raise
    except Exception as exc:
        raise ParsingError(f"Failed to parse document ({mime_type}): {exc}") from exc
