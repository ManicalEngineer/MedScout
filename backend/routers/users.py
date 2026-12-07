from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from pydantic import BaseModel, EmailStr, Field
from typing import Optional
from datetime import date, timedelta, datetime

from database import get_db, release_connection
from models import (
    User, RefillCountdown, AlertSettings, MedicationAlertSubscription,
    ReportFlag,
    TrackedMedication, SubscriptionTier,
)
import apple_auth
import gamification
import nicknames
from rate_limit import limiter
from routers.auth import get_current_user, verify_password
from timeutil import utcnow, ensure_utc

router = APIRouter()


# --- Schemas ---

class UserResponse(BaseModel):
    id: int
    email: str
    caregiver_mode: bool
    subscription_tier: str
    has_password: bool
    nickname: Optional[str] = None
    gamification_enabled: bool = True

    class Config:
        from_attributes = True


class UserUpdate(BaseModel):
    caregiver_mode: Optional[bool] = None
    push_token: Optional[str] = None
    gamification_enabled: Optional[bool] = None


class NicknameUpdate(BaseModel):
    # null clears it
    nickname: Optional[str] = Field(None, max_length=60)


class DeleteAccountRequest(BaseModel):
    # Required only for password accounts — OAuth-only accounts have nothing
    # to check, the current session token is proof enough.
    password: Optional[str] = None


class RefillCountdownUpdate(BaseModel):
    medication_name: str
    last_fill_date: Optional[date] = None
    days_supply: Optional[int] = None
    lead_time_days: Optional[int] = None
    push_notifications_enabled: Optional[bool] = None


class AlertSettingsUpdate(BaseModel):
    radius_miles: Optional[int] = None
    quiet_hours_start: Optional[int] = None
    quiet_hours_end: Optional[int] = None


class TrackedMedicationCreate(BaseModel):
    """Anonymous — no user reference is stored. Auth is required only to
    apply the same per-account rate limit as other write endpoints."""
    medication_name: str
    strength: str


class AlertSubscriptionCreate(BaseModel):
    """The client shows the identity-linking disclosure before calling this
    — the endpoint itself doesn't need a separate consent step."""
    medication_name: str
    strength: str


# --- Helpers ---

def _countdown_response(rc: RefillCountdown) -> dict:
    days_remaining = run_out_date = hunt_start_date = None
    if rc.last_fill_date:
        run_out = rc.last_fill_date + timedelta(days=rc.days_supply)
        hunt_start = run_out - timedelta(days=rc.lead_time_days)
        days_remaining = (run_out - date.today()).days
        run_out_date = run_out
        hunt_start_date = hunt_start
    return {
        "medication_name": rc.medication_name,
        "last_fill_date": rc.last_fill_date,
        "days_supply": rc.days_supply,
        "lead_time_days": rc.lead_time_days,
        "push_notifications_enabled": rc.push_notifications_enabled,
        "days_remaining": days_remaining,
        "run_out_date": run_out_date,
        "hunt_start_date": hunt_start_date,
    }


def _get_or_create_alert_settings(user: User, db: Session) -> AlertSettings:
    settings = db.query(AlertSettings).filter(AlertSettings.user_id == user.id).first()
    if not settings:
        settings = AlertSettings(user_id=user.id)
        db.add(settings)
        db.commit()
        db.refresh(settings)
    return settings


def _effective_tier(user: User) -> str:
    """Downgrade contributor tier if contribution lapsed > 30 days."""
    if (
        user.subscription_tier == SubscriptionTier.contributor
        and user.last_contribution_at is not None
        and (utcnow() - ensure_utc(user.last_contribution_at)) > timedelta(days=30)
    ):
        return SubscriptionTier.free.value
    return user.subscription_tier.value


# --- Routes ---

@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return {
        "id": current_user.id,
        "email": current_user.email,
        "caregiver_mode": current_user.caregiver_mode,
        "subscription_tier": _effective_tier(current_user),
        "has_password": current_user.hashed_password is not None,
        "nickname": current_user.nickname,
        "gamification_enabled": current_user.gamification_enabled,
    }


@router.patch("/me")
@limiter.limit("30/hour")
def update_me(
    request: Request,
    body: UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if body.caregiver_mode is not None:
        current_user.caregiver_mode = body.caregiver_mode
    if body.push_token is not None:
        current_user.push_token = body.push_token
    if body.gamification_enabled is not None:
        current_user.gamification_enabled = body.gamification_enabled
    db.commit()
    return {
        "id": current_user.id,
        "caregiver_mode": current_user.caregiver_mode,
        "gamification_enabled": current_user.gamification_enabled,
    }


def _nickname_taken(db: Session, name: str, except_user_id: int) -> bool:
    return db.query(User.id).filter(
        func.lower(User.nickname) == name.lower(), User.id != except_user_id
    ).first() is not None


@router.get("/me/nickname/suggestions")
@limiter.limit("60/hour")
def nickname_suggestions(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Five ready-made nicknames nobody has, for tap-to-pick."""
    candidates = nicknames.suggestions(count=15)
    taken = {n.lower() for (n,) in db.query(User.nickname).filter(
        func.lower(User.nickname).in_([c.lower() for c in candidates])
    )}
    return {"suggestions": [c for c in candidates if c.lower() not in taken][:5]}


@router.put("/me/nickname")
@limiter.limit("30/hour")
def set_nickname(
    request: Request,
    body: NicknameUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set or (with null) clear the nickname. Only the user ever sees it."""
    if body.nickname is None or not body.nickname.strip():
        current_user.nickname = None
        db.commit()
        return {"nickname": None}
    try:
        name = nicknames.validate(body.nickname)
    except nicknames.NicknameError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if _nickname_taken(db, name, current_user.id):
        raise HTTPException(status_code=409, detail="That nickname is taken. Try one of the suggestions.")
    current_user.nickname = name
    try:
        db.commit()
    except IntegrityError:  # lost a race for the same name
        db.rollback()
        raise HTTPException(status_code=409, detail="That nickname is taken. Try one of the suggestions.")
    return {"nickname": name}


@router.get("/me/refill-countdown")
def get_refill_countdown(
    medication_name: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rc = db.query(RefillCountdown).filter(
        RefillCountdown.user_id == current_user.id,
        RefillCountdown.medication_name == medication_name,
    ).first()
    if not rc:
        rc = RefillCountdown(user_id=current_user.id, medication_name=medication_name)
        db.add(rc)
        db.commit()
        db.refresh(rc)
    return _countdown_response(rc)


@router.put("/me/refill-countdown")
@limiter.limit("30/hour")
def update_refill_countdown(
    request: Request,
    body: RefillCountdownUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rc = db.query(RefillCountdown).filter(
        RefillCountdown.user_id == current_user.id,
        RefillCountdown.medication_name == body.medication_name,
    ).first()
    if not rc:
        rc = RefillCountdown(user_id=current_user.id, medication_name=body.medication_name)
        db.add(rc)

    for field, value in body.model_dump(exclude={"medication_name"}, exclude_none=True).items():
        setattr(rc, field, value)

    db.commit()
    db.refresh(rc)
    return _countdown_response(rc)


@router.get("/me/refill-countdowns")
def list_refill_countdowns(
    current_user: User = Depends(get_current_user),
):
    """Returns all refill countdowns — useful for the Dashboard to find the most urgent."""
    return [_countdown_response(rc) for rc in current_user.refill_countdowns]


@router.delete("/me/refill-countdowns", status_code=204)
def delete_refill_countdowns(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Newer apps keep countdowns on the device and call this after copying them
    down. The other countdown endpoints remain for older app versions."""
    db.query(RefillCountdown).filter(RefillCountdown.user_id == current_user.id).delete()
    db.commit()


@router.get("/me/alert-settings")
def get_alert_settings(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return _get_or_create_alert_settings(current_user, db)


@router.put("/me/alert-settings")
@limiter.limit("30/hour")
def update_alert_settings(
    request: Request,
    body: AlertSettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    settings = _get_or_create_alert_settings(current_user, db)
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(settings, field, value)
    db.commit()
    db.refresh(settings)
    return settings


@router.get("/me/alert-subscriptions")
def list_alert_subscriptions(
    current_user: User = Depends(get_current_user),
):
    return current_user.alert_subscriptions


@router.post("/me/alert-subscriptions", status_code=201)
@limiter.limit("30/hour")
def subscribe_to_alerts(
    request: Request,
    body: AlertSubscriptionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Opt in to restock alerts for one medication. Idempotent — resubscribing
    to one already active just returns it rather than erroring."""
    existing = db.query(MedicationAlertSubscription).filter(
        MedicationAlertSubscription.user_id == current_user.id,
        MedicationAlertSubscription.medication_name == body.medication_name,
        MedicationAlertSubscription.strength == body.strength,
    ).first()
    if existing:
        return existing

    _get_or_create_alert_settings(current_user, db)
    sub = MedicationAlertSubscription(
        user_id=current_user.id,
        medication_name=body.medication_name,
        strength=body.strength,
    )
    db.add(sub)
    db.commit()
    db.refresh(sub)
    return sub


@router.delete("/me/alert-subscriptions", status_code=204)
@limiter.limit("30/hour")
def unsubscribe_from_alerts(
    request: Request,
    body: AlertSubscriptionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    db.query(MedicationAlertSubscription).filter(
        MedicationAlertSubscription.user_id == current_user.id,
        MedicationAlertSubscription.medication_name == body.medication_name,
        MedicationAlertSubscription.strength == body.strength,
    ).delete()
    db.commit()


@router.post("/tracked-medications", status_code=204)
@limiter.limit("30/hour")
def track_medication(
    request: Request,
    body: TrackedMedicationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Anonymous upsert feeding FDA shortage ingestion — auth is required only
    for rate-limiting; the stored row carries no reference back to the user."""
    row = db.query(TrackedMedication).filter(
        TrackedMedication.medication_name == body.medication_name,
        TrackedMedication.strength == body.strength,
    ).first()
    if not row:
        row = TrackedMedication(medication_name=body.medication_name, strength=body.strength)
        db.add(row)
    else:
        row.last_seen_at = utcnow()
    db.commit()


@router.delete("/me", status_code=204)
@limiter.limit("10/hour")
def delete_me(
    request: Request,
    body: DeleteAccountRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Permanently deletes the account and everything attached to it (pharmacies,
    call logs, refill countdowns, alert settings) via the User model's cascade
    relationships. Medication profiles live on-device only and aren't touched
    by this at all. Community reports this user contributed stay on the map;
    they aren't linked to the account, so there is nothing to clear.

    Rate-limited tighter than sibling endpoints: the optional password check
    below means an attacker with a stolen token could otherwise use this as a
    password-guessing oracle.
    """
    if current_user.hashed_password:
        if not body.password or not verify_password(body.password, current_user.hashed_password):
            raise HTTPException(status_code=401, detail="Incorrect password")
    # Apple requires revoking the Sign in with Apple token on deletion. Best
    # effort: a failure is logged and must not leave the user unable to delete.
    if current_user.apple_refresh_token:
        apple_token = current_user.apple_refresh_token
        release_connection(db)  # no pending writes; don't hold a connection across Apple
        apple_auth.revoke_refresh_token(apple_token)
    # Explicit rather than relying on FK ondelete (SQLite doesn't enforce it).
    db.query(ReportFlag).filter(ReportFlag.reporter_id == current_user.id).delete()
    db.delete(current_user)
    db.commit()


@router.get("/me/progress")
def get_my_progress(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Totals, monthly streak, every badge (earned or locked) and the next
    volume badge, for the Profile screen."""
    return gamification.progress(db, current_user)
