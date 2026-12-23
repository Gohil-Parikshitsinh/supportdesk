"""Mock tenant backend API: CareFirst Clinic, an outpatient clinic
(Phase 2). See mock-tenants/kapda-co/main.py for the shared layout notes."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from common import (
    get_idempotent_response,
    get_webhook_secret,
    log_received_webhook_event,
    received_webhook_events,
    remember_idempotent_response,
    require_bearer_token,
    set_webhook_secret,
    verify_signature,
)
from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

app = FastAPI(title="CareFirst Clinic mock API", version="1.0.0")

_NOW = datetime.now(UTC)


class Appointment(BaseModel):
    id: str
    patient_name: str
    phone: str
    slot: datetime
    status: str = "scheduled"


_APPOINTMENTS: dict[str, Appointment] = {
    "APT-1": Appointment(
        id="APT-1", patient_name="Asha Rao", phone="+91-9000000001", slot=_NOW + timedelta(days=1)
    ),
    "APT-2": Appointment(
        id="APT-2", patient_name="Vikram Shah", phone="+91-9000000002", slot=_NOW + timedelta(days=3)
    ),
}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get(
    "/appointments",
    operation_id="list_appointments",
    summary="List a patient's appointments by phone number",
    dependencies=[Depends(require_bearer_token)],
)
def list_appointments(phone: str) -> list[Appointment]:
    return [a for a in _APPOINTMENTS.values() if a.phone == phone and a.status != "cancelled"]


class AppointmentCreateRequest(BaseModel):
    patient_name: str = Field(min_length=1, max_length=200)
    phone: str = Field(min_length=1, max_length=32)
    slot: datetime


@app.post(
    "/appointments",
    operation_id="create_appointment",
    summary="Book a new appointment",
    status_code=201,
    dependencies=[Depends(require_bearer_token)],
)
def create_appointment(
    body: AppointmentCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> Appointment:
    cached = get_idempotent_response(idempotency_key)
    if cached:
        return Appointment.model_validate(cached[1])

    appt = Appointment(
        id=f"APT-{uuid.uuid4().hex[:8]}",
        patient_name=body.patient_name,
        phone=body.phone,
        slot=body.slot,
    )
    _APPOINTMENTS[appt.id] = appt
    remember_idempotent_response(idempotency_key, 201, appt.model_dump(mode="json"))
    return appt


class AppointmentUpdateRequest(BaseModel):
    slot: datetime | None = None
    status: str | None = None


@app.patch(
    "/appointments/{appointment_id}",
    operation_id="update_appointment",
    summary="Reschedule or change the status of an appointment",
    dependencies=[Depends(require_bearer_token)],
)
def update_appointment(appointment_id: str, body: AppointmentUpdateRequest) -> Appointment:
    appt = _APPOINTMENTS.get(appointment_id)
    if appt is None:
        raise HTTPException(status_code=404, detail=f"No such appointment: {appointment_id}")
    if body.slot is not None:
        appt.slot = body.slot
    if body.status is not None:
        appt.status = body.status
    return appt


@app.delete(
    "/appointments/{appointment_id}",
    operation_id="cancel_appointment",
    summary="Cancel an appointment",
    status_code=204,
    dependencies=[Depends(require_bearer_token)],
)
def cancel_appointment(appointment_id: str) -> None:
    appt = _APPOINTMENTS.get(appointment_id)
    if appt is None:
        raise HTTPException(status_code=404, detail=f"No such appointment: {appointment_id}")
    appt.status = "cancelled"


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
