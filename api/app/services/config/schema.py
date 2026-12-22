"""Strict (unknown-key-rejecting) Pydantic model for the tenant policy
YAML. See the schema example in prompts/phase-2-config-tools-prompt.md
and docs/ARCHITECTURE.md's Phase 2 section.

Deliberately does not reference `app.models.tool` or query the DB -- this
module is pure so it can be unit tested without a database. Cross-checking
`actions` keys against known tool names happens one layer up, in
`validator.py`, which does have DB access.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# A `requires` list item is either a bare requirement name (e.g.
# "order_delivered") or a single-key mapping carrying a parameter (e.g.
# {"within_days": 7}) -- both are valid YAML flow-sequence items for
# `requires: [order_delivered, within_days: 7]`.
RequiresItem = str | dict[str, int]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ActionConfig(StrictModel):
    allowed: bool
    max_amount_inr: Annotated[int, Field(gt=0)] | None = None
    requires: list[RequiresItem] = []

    @field_validator("requires")
    @classmethod
    def _requires_items_are_single_key(cls, v: list[RequiresItem]) -> list[RequiresItem]:
        for item in v:
            if isinstance(item, dict) and len(item) != 1:
                raise ValueError(
                    "each mapping item in `requires` must have exactly one key, "
                    f"got {list(item.keys())}"
                )
        return v


class EscalationConfig(StrictModel):
    confidence_below: Annotated[float, Field(ge=0, le=1)]
    topics: list[str] = []
    on_user_request: bool = True


class RetrievalConfig(StrictModel):
    top_k: Annotated[int, Field(gt=0, le=50)] = 8
    rerank_top_n: Annotated[int, Field(gt=0, le=50)] = 4
    require_citation: bool = True

    @model_validator(mode="after")
    def _rerank_not_more_than_top_k(self) -> "RetrievalConfig":
        if self.rerank_top_n > self.top_k:
            raise ValueError("rerank_top_n must not be greater than top_k")
        return self


class TenantConfigYAML(StrictModel):
    tenant: str = Field(min_length=1, max_length=100)
    tone: str = Field(min_length=1)
    languages: list[str] = Field(min_length=1)
    actions: dict[str, ActionConfig] = {}
    escalation: EscalationConfig
    retrieval: RetrievalConfig = RetrievalConfig()


# Re-exported so callers that only need the literal action-config shape
# (e.g. a future policy validator) don't need to import pydantic directly.
ActionRequirement = Literal["order_delivered", "within_days"]
