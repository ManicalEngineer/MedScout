from typing import Literal, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from metrics import mark_active, record_search
from models import AppEvent, User
from timeutil import utcnow
from rate_limit import limiter
from routers.auth import get_current_user
from loops import send_client_event

router = APIRouter()

# Every other Loops event is fired server-side from the business-logic point
# that already knows it happened (report submission, registration, search).
# app_opened_no_action is the one exception — it's a pure client-side
# inactivity timer with no server-observable trigger — so this is the only
# event the client can report directly, and only this one by name.
ClientEventName = Literal["app_opened_no_action"]


class TrackEventRequest(BaseModel):
    event_name: ClientEventName
    event_properties: dict = {}


@router.post("/track", status_code=204)
@limiter.limit("60/hour")
def track_event(
    request: Request,
    body: TrackEventRequest,
    current_user: User = Depends(get_current_user),
):
    # Email comes from the authenticated session, not the request body, so a
    # client can't attribute events to another user's address. LOOPS_API_KEY
    # lives server-side only (see loops.py) — never sent to the mobile app.
    send_client_event(current_user.email, body.event_name, body.event_properties)


class AppEventIn(BaseModel):
    install_id: str = Field(pattern=r"^[0-9a-fA-F-]{36}$")
    name: Literal[
        "app_open", "signed_in", "search", "result_viewed", "call_started",
        "report_started", "report_completed", "permission", "permission_prompted",
        "nudge_scheduled", "nudge_cancelled", "nudge_tapped", "nudge_dismissed",
        "nudge_wrong_place", "nudge_report_time",
    ]
    value: str = Field("", pattern=r"^[a-z_:]{0,32}$")
    platform: Literal["ios", "android"]
    app_version: str = Field("", pattern=r"^[0-9.]{0,16}$")


@router.post("/events", status_code=204)
@limiter.limit("600/hour")
def record_event(
    request: Request,
    body: AppEventIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Signed in only, to keep strangers from writing rows, but the event is
    stored without the account."""
    db.add(AppEvent(day=utcnow().date(), **body.model_dump()))
    if body.name == "app_open":
        mark_active(db, current_user.id)
    db.commit()


class SearchIn(BaseModel):
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    medication_name: str = Field("", max_length=120)
    strength: str = Field("", max_length=60)
    zip_code: Optional[str] = Field(None, pattern=r"^\d{5}$")


@router.post("/search", status_code=204)
@limiter.limit("120/hour")
def record_pharmacy_search(
    request: Request,
    body: SearchIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    record_search(db, body.latitude, body.longitude, body.medication_name, body.strength, body.zip_code)
    db.commit()
