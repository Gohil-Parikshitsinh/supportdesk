from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str


class ReadyCheck(BaseModel):
    ok: bool
    error: str | None = None


class ReadyResponse(BaseModel):
    status: str
    checks: dict[str, ReadyCheck]
