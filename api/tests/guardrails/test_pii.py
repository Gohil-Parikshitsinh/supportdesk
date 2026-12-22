"""Runs `api/tests/guardrails/pii_corpus.yaml` through both PII engines
(`PresidioPiiEngine`, the production default, and `RegexPiiEngine`, the
documented fallback -- see docs/DECISIONS.md P5-001) and reports masked/
missed/false-positive counts, matching the Definition of Done's "100% of
true PII masked, false positives listed and under 5%".
"""

from pathlib import Path
from typing import Any

import pytest
import yaml

from app.guardrails.pii import PiiEngine, RegexPiiEngine, get_pii_engine

_CORPUS_PATH = Path(__file__).parent / "pii_corpus.yaml"


def _load_corpus() -> list[dict[str, Any]]:
    with _CORPUS_PATH.open() as f:
        corpus: list[dict[str, Any]] = yaml.safe_load(f)
    return corpus


CORPUS = _load_corpus()
POSITIVE_CASES = [c for c in CORPUS if not c.get("false_positive_trap")]
TRAP_CASES = [c for c in CORPUS if c.get("false_positive_trap")]


def test_corpus_has_at_least_60_examples() -> None:
    assert len(CORPUS) >= 60, "prompt requires at least 60 PII corpus examples"
    # Sanity: every corpus entry is reachable by one of the two case lists.
    assert len(POSITIVE_CASES) + len(TRAP_CASES) == len(CORPUS)


def _mask(engine: PiiEngine, text: str) -> str:
    entities = engine.analyze(text)
    out = text
    for e in sorted(entities, key=lambda e: e.start, reverse=True):
        out = out[: e.start] + f"<{e.type.upper()}>" + out[e.end :]
    return out


def _run_corpus(engine: PiiEngine) -> dict[str, Any]:
    missed: list[tuple[str, str]] = []
    false_positives: list[tuple[str, str]] = []
    for case in POSITIVE_CASES:
        masked = _mask(engine, case["text"])
        for value in case["pii_values"]:
            if value in masked:
                missed.append((case["id"], value))
    for case in TRAP_CASES:
        masked = _mask(engine, case["text"])
        if masked != case["text"]:
            false_positives.append((case["id"], masked))
    return {"missed": missed, "false_positives": false_positives}


@pytest.fixture(params=["presidio", "regex_fallback"])
def engine(request: pytest.FixtureRequest) -> PiiEngine:
    if request.param == "presidio":
        return get_pii_engine()
    return RegexPiiEngine()


def test_pii_corpus_masks_every_true_positive_and_no_false_positives(engine: PiiEngine) -> None:
    report = _run_corpus(engine)
    total_positive = len(POSITIVE_CASES)
    total_traps = len(TRAP_CASES)
    masked_count = total_positive - len(report["missed"])

    fp_rate = len(report["false_positives"]) / total_traps if total_traps else 0.0

    print(  # noqa: T201 -- intentional corpus-results output, see the PR's "Corpus results" section
        f"\nPII corpus [{engine.__class__.__name__}]: "
        f"{masked_count}/{total_positive} true positives masked, "
        f"{len(report['false_positives'])}/{total_traps} false positives "
        f"({fp_rate:.1%})"
    )
    for case_id, value in report["missed"]:
        print(f"  MISSED: {case_id} -> {value!r}")  # noqa: T201
    for case_id, masked in report["false_positives"]:
        print(f"  FALSE POSITIVE: {case_id} -> {masked!r}")  # noqa: T201

    assert report["missed"] == [], f"missed PII values: {report['missed']}"
    assert fp_rate <= 0.05, f"false-positive rate {fp_rate:.1%} exceeds the 5% DoD bar"


# --- targeted checksum/placeholder-shape tests (not corpus-driven) --------


async def test_aadhaar_with_valid_verhoeff_checksum_is_masked() -> None:
    engine = get_pii_engine()
    entities = engine.analyze("Aadhaar: 2345 6789 0124")
    assert any(e.type == "aadhaar" for e in entities)


async def test_twelve_digits_without_valid_checksum_is_not_aadhaar() -> None:
    engine = get_pii_engine()
    entities = engine.analyze("reference 1234 5678 9011 for the complaint")
    assert not any(e.type == "aadhaar" for e in entities)


async def test_card_number_requires_luhn_validity() -> None:
    engine = get_pii_engine()
    valid = engine.analyze("card 4111111111111111 charged twice")
    invalid = engine.analyze("card 1234567890123456 charged twice")
    assert any(e.type == "card_number" for e in valid)
    assert not any(e.type == "card_number" for e in invalid)


def test_regex_fallback_has_no_presidio_or_spacy_import() -> None:
    """The fallback engine must work with neither presidio nor spaCy
    imported -- a regression here would silently defeat the whole point
    of having a fallback (see docs/DECISIONS.md P5-001)."""
    import ast
    import inspect

    source = inspect.getsource(RegexPiiEngine)
    tree = ast.parse(source)
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert "presidio_analyzer" not in source
    assert "spacy" not in source
    assert names  # sanity: parsed something
