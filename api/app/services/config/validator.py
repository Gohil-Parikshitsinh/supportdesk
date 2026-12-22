"""Parses + validates tenant policy YAML.

Uses ruamel.yaml's round-trip loader (not PyYAML) specifically because it
keeps a line/column map (`.lc.data`) for every mapping/sequence node, which
is what lets `POST /v1/config/validate` return `{path, line, message}`
instead of just a path -- a real usability requirement for a YAML config
product, not a nice-to-have.
"""

from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from app.services.config.schema import TenantConfigYAML

_yaml = YAML(typ="rt")


@dataclass
class ConfigIssue:
    path: str
    line: int | None
    message: str


@dataclass
class ValidationOutcome:
    valid: bool
    errors: list[ConfigIssue] = field(default_factory=list)
    warnings: list[ConfigIssue] = field(default_factory=list)
    parsed: dict[str, Any] | None = None


def _line_for_path(data: Any, loc: tuple[int | str, ...]) -> int | None:
    """Best-effort: walks the ruamel-loaded structure along a pydantic
    error `loc` tuple, returning the 1-indexed source line of the last
    path segment that still resolves. Returns None rather than raising --
    a missing line number is a minor UX regression, not a correctness bug.
    """
    node = data
    line: int | None = None
    for key in loc:
        lc = getattr(node, "lc", None)
        if lc is not None and hasattr(lc, "data"):
            entry = lc.data.get(key)
            if entry:
                line = entry[0] + 1
        if isinstance(node, dict) and key in node:
            node = node[key]
            continue
        if isinstance(node, list) and isinstance(key, int) and 0 <= key < len(node):
            node = node[key]
            continue
        break
    return line


def validate_yaml(
    yaml_text: str, known_tool_names: set[str] | None = None
) -> ValidationOutcome:
    """Pure function: no DB access. `known_tool_names`, when given, drives
    the "an `actions` key doesn't match any imported tool" warning -- the
    caller (service.py) is responsible for loading that set from the DB,
    so this module stays unit-testable without one.
    """
    try:
        data = _yaml.load(yaml_text)
    except YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = (mark.line + 1) if mark is not None else None
        return ValidationOutcome(
            valid=False, errors=[ConfigIssue(path="", line=line, message=str(exc))]
        )

    if data is None or not isinstance(data, dict):
        return ValidationOutcome(
            valid=False,
            errors=[ConfigIssue(path="", line=1, message="Config must be a YAML mapping")],
        )

    try:
        model = TenantConfigYAML.model_validate(dict(data))
    except ValidationError as exc:
        errors = []
        for err in exc.errors():
            path = ".".join(str(p) for p in err["loc"])
            errors.append(
                ConfigIssue(path=path, line=_line_for_path(data, err["loc"]), message=err["msg"])
            )
        return ValidationOutcome(valid=False, errors=errors)

    warnings: list[ConfigIssue] = []
    if known_tool_names is not None:
        for action_name in model.actions:
            if action_name not in known_tool_names:
                warnings.append(
                    ConfigIssue(
                        path=f"actions.{action_name}",
                        line=_line_for_path(data, ("actions", action_name)),
                        message=(
                            f"No tool named '{action_name}' is imported yet -- this action "
                            "will have no effect until a matching tool exists"
                        ),
                    )
                )

    return ValidationOutcome(
        valid=True, warnings=warnings, parsed=model.model_dump(mode="json")
    )
