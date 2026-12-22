"""Chunks parsed paragraphs by heading, targeting ~500 tokens per chunk
with 15% overlap, never splitting mid-sentence (Phase 1 fixed choice --
see docs/ARCHITECTURE.md "Phase 1: Retrieval").

Token counting is a whitespace-split word count, not a model tokenizer --
a deliberate approximation that's locale-agnostic (works the same for
English, Hindi and Gujarati, all space-separated scripts) and needs no
extra dependency; it's "about 500 tokens" by design, not an exact budget.

Sentences are split on ., !, ? and the Devanagari danda (।, U+0964),
used as a sentence terminator in Hindi/Gujarati running text.
"""

import re
from dataclasses import dataclass

from worker.ingestion.parsing import ParsedParagraph

TARGET_TOKENS = 500
OVERLAP_RATIO = 0.15

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?\u0964])\s+")


@dataclass(frozen=True)
class DocumentChunk:
    content: str
    section: str | None
    page: int | None


def count_tokens(text: str) -> int:
    return len(text.split())


def split_sentences(text: str) -> list[str]:
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    return sentences or ([text.strip()] if text.strip() else [])


def _group_by_section(
    paragraphs: list[ParsedParagraph],
) -> list[tuple[str | None, list[tuple[str, int | None]]]]:
    """Groups consecutive paragraphs that share the same heading path
    into (section, [(sentence, page), ...]) runs, splitting each
    paragraph into sentences first -- the windowing step below never
    needs to re-split a paragraph mid-sentence because it already only
    ever works with whole sentences.
    """
    groups: list[tuple[str | None, list[tuple[str, int | None]]]] = []
    current_section: str | None = None
    current_sentences: list[tuple[str, int | None]] = []

    for paragraph in paragraphs:
        if not groups and not current_sentences:
            current_section = paragraph.section
        elif paragraph.section != current_section:
            groups.append((current_section, current_sentences))
            current_section = paragraph.section
            current_sentences = []

        for sentence in split_sentences(paragraph.text):
            current_sentences.append((sentence, paragraph.page))

    if current_sentences:
        groups.append((current_section, current_sentences))
    return groups


def _window_section(
    section: str | None, sentences: list[tuple[str, int | None]]
) -> list[DocumentChunk]:
    chunks: list[DocumentChunk] = []
    window: list[tuple[str, int | None]] = []
    window_tokens = 0
    i = 0

    while i < len(sentences):
        sentence, page = sentences[i]
        tokens = count_tokens(sentence)

        if window and window_tokens + tokens > TARGET_TOKENS:
            chunks.append(_finalize_window(window, section))
            overlap_tokens = int(window_tokens * OVERLAP_RATIO)
            window, window_tokens = _take_overlap_tail(window, overlap_tokens)
            continue

        window.append((sentence, page))
        window_tokens += tokens
        i += 1

    if window:
        chunks.append(_finalize_window(window, section))

    return chunks


def _take_overlap_tail(
    window: list[tuple[str, int | None]], overlap_tokens: int
) -> tuple[list[tuple[str, int | None]], int]:
    if overlap_tokens <= 0:
        return [], 0
    tail: list[tuple[str, int | None]] = []
    tail_tokens = 0
    for sentence, page in reversed(window):
        tokens = count_tokens(sentence)
        if tail and tail_tokens + tokens > overlap_tokens:
            break
        tail.insert(0, (sentence, page))
        tail_tokens += tokens
    return tail, tail_tokens


def _finalize_window(window: list[tuple[str, int | None]], section: str | None) -> DocumentChunk:
    content = " ".join(sentence for sentence, _ in window)
    page = next((p for _, p in window if p is not None), None)
    return DocumentChunk(content=content, section=section, page=page)


def chunk_document(paragraphs: list[ParsedParagraph]) -> list[DocumentChunk]:
    chunks: list[DocumentChunk] = []
    for section, sentences in _group_by_section(paragraphs):
        chunks.extend(_window_section(section, sentences))
    return chunks
