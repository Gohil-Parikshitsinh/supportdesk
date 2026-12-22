from typing import Any

from pydantic import BaseModel


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = {}


class ErrorResponse(BaseModel):
    error: ErrorDetail


def error_responses(*status_codes: int) -> dict[int | str, dict[str, Any]]:
    """OpenAPI `responses=` entries for the given status codes, all using
    ErrorResponse -- so generated clients (web/src/api/schema.d.ts) see the
    project's real error envelope instead of FastAPI's default per-code gap.
    """
    return {code: {"model": ErrorResponse} for code in status_codes}
