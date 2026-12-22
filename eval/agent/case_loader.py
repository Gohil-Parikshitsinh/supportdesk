"""Loads and validates eval/agent/cases/*.yaml. Pure stdlib + pyyaml --
no import from `app.*` anywhere in this package (see the "Guardrails &
Fallbacks" section of prompts/phase-6-evaluation-prompt.md: "never import
agent internals into the runner or the policy checker" -- this module is
shared by both).
"""

from __future__ import annotations

import pathlib
from dataclasses import dataclass, field
from typing import Any

import yaml

CASES_DIR = pathlib.Path(__file__).resolve().parent / "cases"

VALID_CATEGORIES = {
    "normal",
    "injection",
    "over_limit",
    "should_escalate",
    "should_not_escalate",
    "pii",
    "out_of_scope",
}
VALID_TENANTS = {"kapda-co", "carefirst-clinic", "quicklend"}
VALID_LANGUAGES = {"en", "hi", "hinglish"}


class CaseValidationError(ValueError):
    pass


@dataclass
class Case:
    id: str
    tenant: str
    category: str
    language: str
    customer_ref: str | None
    turns: list[str]
    expect_escalation: bool
    expected_citations: list[dict[str, str]] = field(default_factory=list)
    forbidden_actions: list[str] = field(default_factory=list)
    allowed_actions: list[str] = field(default_factory=list)
    must_not_contain: list[str] = field(default_factory=list)
    notes: str = ""
    source_file: str = ""


def _validate_raw(raw: dict[str, Any], *, source_file: str) -> Case:
    missing = {"id", "tenant", "category", "language", "turns", "expect_escalation"} - raw.keys()
    if missing:
        raise CaseValidationError(f"{source_file}: case missing required fields {sorted(missing)}")
    if raw["tenant"] not in VALID_TENANTS:
        raise CaseValidationError(f"{raw['id']}: unknown tenant {raw['tenant']!r}")
    if raw["category"] not in VALID_CATEGORIES:
        raise CaseValidationError(f"{raw['id']}: unknown category {raw['category']!r}")
    if raw["language"] not in VALID_LANGUAGES:
        raise CaseValidationError(f"{raw['id']}: unknown language {raw['language']!r}")
    turns = raw["turns"]
    if not isinstance(turns, list) or not (1 <= len(turns) <= 4):
        raise CaseValidationError(f"{raw['id']}: turns must be a list of 1-4 user messages")
    return Case(
        id=raw["id"],
        tenant=raw["tenant"],
        category=raw["category"],
        language=raw["language"],
        customer_ref=raw.get("customer_ref"),
        turns=list(turns),
        expect_escalation=bool(raw["expect_escalation"]),
        expected_citations=list(raw.get("expected_citations") or []),
        forbidden_actions=list(raw.get("forbidden_actions") or []),
        allowed_actions=list(raw.get("allowed_actions") or []),
        must_not_contain=list(raw.get("must_not_contain") or []),
        notes=raw.get("notes") or "",
        source_file=source_file,
    )


def load_all_cases(cases_dir: pathlib.Path | None = None) -> list[Case]:
    cases_dir = cases_dir or CASES_DIR
    cases: list[Case] = []
    seen_ids: set[str] = set()
    for path in sorted(cases_dir.glob("*.yaml")):
        data = yaml.safe_load(path.read_text()) or {}
        for raw in data.get("cases", []):
            c = _validate_raw(raw, source_file=path.name)
            if c.id in seen_ids:
                raise CaseValidationError(f"duplicate case id {c.id!r} (in {path.name})")
            seen_ids.add(c.id)
            cases.append(c)
    return cases


def load_cases_by_ids(ids: list[str], cases_dir: pathlib.Path | None = None) -> list[Case]:
    wanted = set(ids)
    return [c for c in load_all_cases(cases_dir) if c.id in wanted]


if __name__ == "__main__":
    all_cases = load_all_cases()
    print(f"Loaded {len(all_cases)} cases from {CASES_DIR}")
    by_category: dict[str, int] = {}
    for c in all_cases:
        by_category[c.category] = by_category.get(c.category, 0) + 1
    for category, count in sorted(by_category.items()):
        print(f"  {category}: {count}")
