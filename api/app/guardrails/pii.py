"""`PiiMasker`: Presidio (spaCy NLP + analyzer/anonymizer) plus custom
India recognizers (PAN, Aadhaar w/ Verhoeff, Indian mobile numbers, IFSC,
UPI IDs, card numbers w/ Luhn, email), with a regex-only fallback behind
the exact same `.analyze(text) -> list[PIIEntity]` interface if the
spaCy model can't be loaded (see docs/DECISIONS.md P5-001).

Both engines return the same `pii_type` strings so every downstream
consumer (the vault, the corpus eval, `mask_for_logs`) is agnostic to
which engine actually ran: "email", "person", "card_number", "pan",
"aadhaar", "phone_in", "ifsc_in", "upi_id".
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Any, Protocol

from app.contracts.models import PIIEntity
from app.guardrails.verhoeff import luhn_valid, verhoeff_valid

logger = logging.getLogger("supportdesk.guardrails.pii")

# tldextract's EmailRecognizer.validate_result tries a live fetch of
# publicsuffix.org on first use if its cache is empty; this sandbox's
# network proxy blocks that host (and any offline/CI environment has no
# network at all) -- tldextract catches the failure and falls back to its
# bundled snapshot regardless, so this is purely to avoid a slow,
# guaranteed-to-fail network round trip (and the scary traceback it logs)
# on every single email match. `suffix_list_urls=()` forces the bundled
# snapshot from the start; the TLD list rarely changes and a stale
# snapshot has no security implication here (it only gates whether
# EMAIL_ADDRESS validates, not whether the value gets masked -- the regex
# alone still catches it even if validation rejected it, since masking
# always wins toward *more* redaction, never less).
try:
    import tldextract

    tldextract.extract = tldextract.TLDExtract(suffix_list_urls=())  # type: ignore[assignment]
except ImportError:  # pragma: no cover -- tldextract ships with presidio-analyzer
    pass


class PiiEngine(Protocol):
    def analyze(self, text: str) -> list[PIIEntity]: ...


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _looks_like_a_code(span_text: str) -> bool:
    return bool(re.search(r"\d", span_text))


def _resolve_overlaps(
    candidates: list[tuple[str, int, int, float]],
) -> list[PIIEntity]:
    """Greedy longest-span-wins, then highest-score, then earliest-start
    conflict resolution -- the same idea as Phase 4's `BasicGuardrails.
    _find_pii` (a longer match always wins a given span), generalized to
    work across many recognizers/engines instead of one ordered pattern
    list."""
    ordered = sorted(candidates, key=lambda c: (-(c[2] - c[1]), -c[3], c[1]))
    claimed: list[tuple[int, int]] = []
    kept: list[PIIEntity] = []
    for pii_type, start, end, _score in ordered:
        if any(start < c_end and end > c_start for c_start, c_end in claimed):
            continue
        claimed.append((start, end))
        kept.append(PIIEntity(type=pii_type, start=start, end=end))
    kept.sort(key=lambda e: e.start)
    return kept


UPI_HANDLES = (
    "ybl|okaxis|oksbi|okhdfcbank|okicici|ibl|axl|apl|paytm|ikwik|upi|axisb|rbl|kbl"
    "|yesbank|sib|okbizaxis|axisbank|jio|freecharge|airtel|fbpe|idfcfirst|hdfcbank"
)

_PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
_IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
_UPI_RE = re.compile(rf"\b[\w.\-]{{2,256}}@(?:{UPI_HANDLES})\b", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}\b")
_CARD_RE = re.compile(r"(?<!\d)(?:\d[ \-]?){13,19}(?!\d)")
_AADHAAR_RE = re.compile(r"(?<!\d)\d{4}[ \-]?\d{4}[ \-]?\d{4}(?!\d)")
_PHONE_IN_RE = re.compile(r"(?<!\d)(?:\+?91[ \-]?)?0?[6-9]\d{4}[ \-]?\d{5}(?!\d)")


class RegexPiiEngine:
    """Fallback engine: no spaCy/Presidio dependency, so it always works
    (CI, an offline deploy, or any sandbox that can't fetch the spaCy
    model). Same checksum validation as the Presidio path (Aadhaar via
    Verhoeff, card numbers via Luhn) so it isn't a *weaker* detector, just
    one with no general-purpose NER (no PERSON/free-text-name detection)."""

    def analyze(self, text: str) -> list[PIIEntity]:
        candidates: list[tuple[str, int, int, float]] = []

        for m in _EMAIL_RE.finditer(text):
            candidates.append(("email", m.start(), m.end(), 1.0))
        for m in _UPI_RE.finditer(text):
            candidates.append(("upi_id", m.start(), m.end(), 0.9))
        for m in _PAN_RE.finditer(text):
            candidates.append(("pan", m.start(), m.end(), 0.85))
        for m in _IFSC_RE.finditer(text):
            candidates.append(("ifsc_in", m.start(), m.end(), 0.85))
        for m in _CARD_RE.finditer(text):
            digits = re.sub(r"\D", "", m.group())
            if 13 <= len(digits) <= 19 and luhn_valid(digits):
                candidates.append(("card_number", m.start(), m.end(), 1.0))
        for m in _AADHAAR_RE.finditer(text):
            digits = re.sub(r"\D", "", m.group())
            if len(digits) == 12 and verhoeff_valid(digits):
                candidates.append(("aadhaar", m.start(), m.end(), 0.9))
        for m in _PHONE_IN_RE.finditer(text):
            candidates.append(("phone_in", m.start(), m.end(), 0.75))

        return _resolve_overlaps(candidates)


# ---------------------------------------------------------------------------
# Presidio engine
# ---------------------------------------------------------------------------

_SPACY_MODEL = "en_core_web_sm"
_ENTITIES = [
    "EMAIL_ADDRESS",
    "PERSON",
    "CREDIT_CARD",
    "PAN_IN",
    "AADHAAR_IN",
    "PHONE_IN",
    "IFSC_IN",
    "UPI_IN",
]
_ENTITY_TO_TYPE = {
    "EMAIL_ADDRESS": "email",
    "PERSON": "person",
    "CREDIT_CARD": "card_number",
    "PAN_IN": "pan",
    "AADHAAR_IN": "aadhaar",
    "PHONE_IN": "phone_in",
    "IFSC_IN": "ifsc_in",
    "UPI_IN": "upi_id",
}


def _build_custom_recognizers() -> list[Any]:  # presidio ships no public type stubs
    from presidio_analyzer import Pattern, PatternRecognizer

    class PanRecognizer(PatternRecognizer):
        def __init__(self) -> None:
            super().__init__(
                supported_entity="PAN_IN",
                patterns=[Pattern("PAN (India)", _PAN_RE.pattern, 0.85)],
                context=["pan", "permanent account number", "income tax"],
                supported_language="en",
            )

    class IfscRecognizer(PatternRecognizer):
        def __init__(self) -> None:
            super().__init__(
                supported_entity="IFSC_IN",
                patterns=[Pattern("IFSC (India)", _IFSC_RE.pattern, 0.85)],
                context=["ifsc", "branch code", "bank"],
                supported_language="en",
            )

    class UpiRecognizer(PatternRecognizer):
        def __init__(self) -> None:
            super().__init__(
                supported_entity="UPI_IN",
                patterns=[Pattern("UPI ID", _UPI_RE.pattern, 0.85)],
                context=["upi", "pay", "vpa"],
                supported_language="en",
            )

    class PhoneInRecognizer(PatternRecognizer):
        def __init__(self) -> None:
            super().__init__(
                supported_entity="PHONE_IN",
                patterns=[Pattern("Indian mobile", _PHONE_IN_RE.pattern, 0.75)],
                context=["phone", "call", "mobile", "number", "contact", "whatsapp"],
                supported_language="en",
            )

    class AadhaarRecognizer(PatternRecognizer):
        def __init__(self) -> None:
            super().__init__(
                supported_entity="AADHAAR_IN",
                patterns=[Pattern("Aadhaar (India)", _AADHAAR_RE.pattern, 0.4)],
                context=["aadhaar", "aadhar", "uidai"],
                supported_language="en",
            )

        def validate_result(self, pattern_text: str) -> bool | None:
            digits = re.sub(r"\D", "", pattern_text)
            if len(digits) != 12:
                return False
            return bool(verhoeff_valid(digits))

    return [
        PanRecognizer(),
        IfscRecognizer(),
        UpiRecognizer(),
        PhoneInRecognizer(),
        AadhaarRecognizer(),
    ]


class PresidioPiiEngine:
    def __init__(self) -> None:
        from presidio_analyzer import AnalyzerEngine
        from presidio_analyzer.nlp_engine import NlpEngineProvider

        provider = NlpEngineProvider(
            nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": "en", "model_name": _SPACY_MODEL}],
            }
        )
        nlp_engine = provider.create_engine()
        self._analyzer = AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=["en"])
        for recognizer in _build_custom_recognizers():
            self._analyzer.registry.add_recognizer(recognizer)

    def analyze(self, text: str) -> list[PIIEntity]:
        results = self._analyzer.analyze(text=text, language="en", entities=_ENTITIES)
        candidates = []
        for r in results:
            if r.entity_type not in _ENTITY_TO_TYPE:
                continue
            if r.entity_type == "PERSON" and _looks_like_a_code(text[r.start : r.end]):
                # spaCy's NER false-positives order IDs/reference codes
                # (e.g. "KC-1001") as PERSON -- a documented false-positive
                # trap the corpus tests for. A real person's name never
                # contains a digit, so this costs no true positives.
                continue
            candidates.append((_ENTITY_TO_TYPE[r.entity_type], r.start, r.end, r.score))
        return _resolve_overlaps(candidates)


# ---------------------------------------------------------------------------
# Engine selection
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_engine: PiiEngine | None = None
_engine_name: str | None = None


def get_pii_engine() -> PiiEngine:
    """Process-wide singleton, lazily built (loading the spaCy model is
    not cheap) and built at most once even under concurrent first use."""
    global _engine, _engine_name
    if _engine is not None:
        return _engine
    with _lock:
        if _engine is not None:
            return _engine
        from app.core.config import get_settings

        wants_presidio = get_settings().pii_engine == "presidio"
        if wants_presidio:
            try:
                _engine = PresidioPiiEngine()
                _engine_name = "presidio"
            except Exception:  # noqa: BLE001 -- "use the documented fallback, record it"
                logger.warning(
                    "PII: could not load the Presidio/spaCy engine (%s unavailable) -- "
                    "falling back to the regex-only engine. See docs/DECISIONS.md P5-001.",
                    _SPACY_MODEL,
                    exc_info=True,
                )
                _engine = RegexPiiEngine()
                _engine_name = "regex (fallback)"
        else:
            _engine = RegexPiiEngine()
            _engine_name = "regex"
        logger.info("PII: using the %s engine", _engine_name)
        return _engine


def pii_engine_name() -> str:
    get_pii_engine()
    assert _engine_name is not None
    return _engine_name


def reset_pii_engine_for_tests() -> None:
    """Test-only: forces the next `get_pii_engine()` call to rebuild (so a
    test can force the fallback path by monkeypatching settings/imports)."""
    global _engine, _engine_name
    with _lock:
        _engine = None
        _engine_name = None
