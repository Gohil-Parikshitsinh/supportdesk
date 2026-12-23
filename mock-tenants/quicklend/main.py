"""Mock tenant backend API: QuickLend, a small-loan fintech (Phase 2).
See mock-tenants/kapda-co/main.py for the shared layout notes.

Loan/account data here is pre-masked in the fixtures themselves (e.g.
`account_number_masked`) -- this mock API never holds or returns an
unmasked account number, matching the real QuickLend tenant config's rule
("masks account data") that seed/configs/quicklend.yaml documents.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from common import (
    get_webhook_secret,
    log_received_webhook_event,
    received_webhook_events,
    require_bearer_token,
    set_webhook_secret,
    verify_signature,
)
from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

app = FastAPI(title="QuickLend mock API", version="1.0.0")

_TODAY = datetime.now(UTC).date()


class Loan(BaseModel):
    loan_id: str
    status: Literal["active", "overdue", "closed"]
    principal_inr: int
    outstanding_inr: int
    account_number_masked: str


class EmiInstallment(BaseModel):
    due_date: date
    amount_inr: int
    paid: bool


_LOANS: dict[str, Loan] = {
    "QL-5001": Loan(
        loan_id="QL-5001",
        status="active",
        principal_inr=50000,
        outstanding_inr=32000,
        account_number_masked="XXXXXX4821",
    ),
    "QL-5002": Loan(
        loan_id="QL-5002",
        status="overdue",
        principal_inr=20000,
        outstanding_inr=20000,
        account_number_masked="XXXXXX1190",
    ),
}
_EMI_SCHEDULES: dict[str, list[EmiInstallment]] = {
    "QL-5001": [
        EmiInstallment(due_date=_TODAY - timedelta(days=30), amount_inr=5000, paid=True),
        EmiInstallment(due_date=_TODAY, amount_inr=5000, paid=False),
        EmiInstallment(due_date=_TODAY + timedelta(days=30), amount_inr=5000, paid=False),
    ],
    "QL-5002": [
        EmiInstallment(due_date=_TODAY - timedelta(days=60), amount_inr=4000, paid=False),
    ],
}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get(
    "/loans/{loan_id}",
    operation_id="get_loan",
    summary="Get a loan's status and outstanding balance",
    dependencies=[Depends(require_bearer_token)],
)
def get_loan(loan_id: str) -> Loan:
    loan = _LOANS.get(loan_id)
    if loan is None:
        raise HTTPException(status_code=404, detail=f"No such loan: {loan_id}")
    return loan


@app.get(
    "/loans/{loan_id}/emi-schedule",
    operation_id="get_emi_schedule",
    summary="Get a loan's EMI installment schedule",
    dependencies=[Depends(require_bearer_token)],
)
def get_emi_schedule(loan_id: str) -> list[EmiInstallment]:
    if loan_id not in _LOANS:
        raise HTTPException(status_code=404, detail=f"No such loan: {loan_id}")
    return _EMI_SCHEDULES.get(loan_id, [])


class KycReuploadRequest(BaseModel):
    loan_id: str = Field(min_length=1)


@app.post(
    "/kyc/reupload-link",
    operation_id="request_kyc_reupload_link",
    summary="Generate a one-time KYC document re-upload link for a loan",
    status_code=201,
    dependencies=[Depends(require_bearer_token)],
)
def request_kyc_reupload_link(body: KycReuploadRequest) -> dict[str, Any]:
    if body.loan_id not in _LOANS:
        raise HTTPException(status_code=404, detail=f"No such loan: {body.loan_id}")
    token = uuid.uuid4().hex
    return {
        "loan_id": body.loan_id,
        "reupload_url": f"https://quicklend.example/kyc/reupload/{token}",
        "expires_in_seconds": 3600,
    }


@app.post("/webhooks/supportdesk", operation_id="receive_supportdesk_webhook", include_in_schema=False)
async def receive_supportdesk_webhook(
    request: Request, x_supportdesk_signature: str | None = Header(default=None)
) -> dict[str, Any]:
    secret = get_webhook_secret()
    raw_body = await request.body()
    if secret is None:
        raise HTTPException(status_code=503, detail="Webhook secret not configured yet")
    if not x_supportdesk_signature:
        raise HTTPException(status_code=401, detail="Missing X-SupportDesk-Signature header")
    ok, reason = verify_signature(secret, x_supportdesk_signature, raw_body)
    if not ok:
        raise HTTPException(status_code=401, detail=f"Signature verification failed: {reason}")
    envelope = await request.json()
    log_received_webhook_event(envelope)
    return {"received": True}


@app.get("/webhooks/received", include_in_schema=False)
def list_received_webhooks() -> list[dict[str, Any]]:
    return received_webhook_events()


@app.post("/admin/webhook-secret", include_in_schema=False, dependencies=[Depends(require_bearer_token)])
def admin_set_webhook_secret(body: dict[str, str] = Body(...)) -> dict[str, bool]:
    set_webhook_secret(body["secret"])
    return {"ok": True}
