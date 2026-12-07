from fastapi import APIRouter, Depends, Query, HTTPException, Request
from sqlalchemy.orm import Session
from sqlalchemy import desc
from pydantic import BaseModel, Field
from typing import Literal, Optional
import logging
from datetime import datetime, timedelta
from math import radians, cos, sin, asin, sqrt

from database import get_db
from models import (
    AvailabilityReport, CallLog, CallStatus, ReportFlag, ReportSource,
    ShortageStatus, User, SubscriptionTier,
)
from routers.auth import get_current_user
from routers.pharmacies import _geocode_address
from rate_limit import limiter
from timeutil import utcnow, ensure_utc
from notifications import notify_restock
from database import release_connection
from caches import shortage_cache, heatmap_cache, map_community_cache
from areas import area_for_zip
from gamification import (
    CHANNEL_MANUAL, record_contribution, send_contribution_events, remove_from_area_tally,
    area_counts, present_count, visible_new_badges,
)

router = APIRouter()
logger = logging.getLogger(__name__)

# A report flagged by this many different users is hidden until reviewed.
REPORT_HIDE_THRESHOLD = 3
FLAG_REASONS = ("wrong_or_outdated", "spam", "abusive")


# --- Schemas ---

# A request waiting on another request's identical DB query gives up after this
# long and runs the query itself (statement_timeout is 15 s). While it waits it
# holds no pooled connection (release_connection).
CACHE_WAIT_SECONDS = 5.0
REPORT_MIN_INTERVAL_SECONDS = 60  # per-account gap between reports (anti-poisoning)


class ReportCreate(BaseModel):
    pharmacy_name: str = Field(min_length=1, max_length=200)
    pharmacy_address: Optional[str] = Field(None, max_length=300)
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    zip_code: Optional[str] = Field(None, pattern=r"^\d{5}$")
    medication_name: str = Field(min_length=1, max_length=120)
    strength: str = Field(min_length=1, max_length=60)
    status: CallStatus
    entry_method: Optional[Literal["call", "manual", "nudge"]] = None


def _norm(value: Optional[str]) -> Optional[str]:
    """Strip + lowercase a search term, or None if empty. Applied before the query
    runs so the cache key and the query always agree (icontains is case-insensitive
    anyway, so only the stripping can change results)."""
    value = (value or "").strip().lower()
    return value or None


def _trust_level(reported_at: datetime) -> str:
    age = utcnow() - ensure_utc(reported_at)
    if age < timedelta(hours=2):
        return "fresh"
    if age < timedelta(hours=24):
        return "aging"
    return "stale"


def _report_response(r: AvailabilityReport) -> dict:
    return {
        "id": r.id,
        "pharmacy_name": r.pharmacy_name,
        "pharmacy_address": r.pharmacy_address,
        "latitude": r.latitude,
        "longitude": r.longitude,
        "zip_code": r.zip_code,
        "medication_name": r.medication_name,
        "strength": r.strength,
        "status": r.status.value,
        "source": r.source.value,
        "reported_at": ensure_utc(r.reported_at),
        "trust_level": _trust_level(r.reported_at),
    }


def _call_as_report(c: CallLog) -> dict:
    """Convert a user's own CallLog into the same shape as an AvailabilityReport."""
    p = c.pharmacy
    return {
        "id": c.id,
        "pharmacy_name": p.name if p else "",
        "pharmacy_address": p.address if p else None,
        "latitude": p.latitude if p else None,
        "longitude": p.longitude if p else None,
        "zip_code": p.zip_code if p else None,
        "medication_name": c.medication_name or "",
        "strength": c.strength or "",
        "status": c.status.value,
        "source": "my_logs",
        "reported_at": ensure_utc(c.called_at),
        "trust_level": _trust_level(c.called_at),
    }


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
    a = sin((lat2-lat1)/2)**2 + cos(lat1)*cos(lat2)*sin((lon2-lon1)/2)**2
    return 2 * R * asin(sqrt(a))


def _promote_contributor(user: User, db: Session):
    """Auto-promote to contributor; auto-downgrade if lapsed > 30 days."""
    if user.last_contribution_at:
        age = utcnow() - ensure_utc(user.last_contribution_at)
        if age < timedelta(days=30) and user.subscription_tier == SubscriptionTier.free:
            user.subscription_tier = SubscriptionTier.contributor
        elif age >= timedelta(days=30) and user.subscription_tier == SubscriptionTier.contributor:
            user.subscription_tier = SubscriptionTier.free
    db.commit()


# --- Routes ---

@router.get("/map")
def get_map_reports(
    lat: Optional[float] = Query(None),
    lng: Optional[float] = Query(None),
    radius_miles: float = Query(25),
    zip_code: Optional[str] = Query(None),
    medication_name: Optional[str] = Query(None),
    strength: Optional[str] = Query(None),
    sources: Optional[str] = Query(
        None,
        description="Comma-separated subset of: my_logs, community, fda, ashp. Defaults to community+fda+ashp.",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    medication_name, strength = _norm(medication_name), _norm(strength)
    _promote_contributor(current_user, db)
    is_contributor = (
        current_user.subscription_tier in (SubscriptionTier.contributor, SubscriptionTier.premium)
    )

    selected = {s.strip() for s in sources.split(",") if s.strip()} if sources else {"community", "fda", "ashp"}
    results = []
    my_contributed = []

    if "my_logs" in selected:
        cutoff = utcnow() - timedelta(hours=48)
        q = db.query(CallLog).filter(
            CallLog.user_id == current_user.id,
            CallLog.called_at >= cutoff,
        )
        my_calls = q.order_by(desc(CallLog.called_at)).all()
        results += [_call_as_report(c) for c in my_calls]
        # A contributed call already appears once via its CallLog above. Reports
        # carry no link back to a user, so match the report it spawned by content
        # (computed here, from the caller's own calls, never stored).
        my_contributed = [c for c in my_calls if c.contributed_to_community]

    # Give-to-get: other people's reports are the core value here, so they're
    # the thing withheld from non-contributors (mirrors /heatmap's gate).
    # A user's own logs above are unaffected — that's their private data.
    requested_community = selected & {"community", "fda", "ashp"}
    community_locked = bool(requested_community) and not is_contributor
    report_sources = requested_community if is_contributor else set()
    if report_sources:
        # The query part is identical for every user, so it is cached briefly
        # (see caches.py). Everything user-specific is applied after the lookup.
        def load_community():
            cutoff = utcnow() - timedelta(hours=48)
            q = db.query(AvailabilityReport).filter(
                AvailabilityReport.reported_at >= cutoff,
                AvailabilityReport.source.in_(report_sources),
                AvailabilityReport.hidden_at.is_(None),
                # A report whose pharmacy location couldn't be confirmed has no
                # coordinates; it can't be placed, so it never goes on the map.
                AvailabilityReport.latitude.isnot(None),
                AvailabilityReport.longitude.isnot(None),
            )
            if medication_name:
                q = q.filter(AvailabilityReport.medication_name.icontains(medication_name, autoescape=True))
            if strength:
                q = q.filter(AvailabilityReport.strength.icontains(strength, autoescape=True))
            if zip_code:
                q = q.filter(AvailabilityReport.zip_code == zip_code)
            rows = q.order_by(desc(AvailabilityReport.reported_at)).limit(500).all()
            return [_report_response(r) for r in rows], None

        cache_key = (
            frozenset(report_sources),
            medication_name or "",
            strength or "",
            zip_code or "",
        )
        community_reports = map_community_cache.get_or_load(
            cache_key, load_community, wait_timeout=CACHE_WAIT_SECONDS, on_wait=lambda: release_connection(db)
        )
        # Reports this user flagged stay hidden for them, even before the
        # threshold hides them for everyone.
        flagged_ids = {rid for (rid,) in db.query(ReportFlag.report_id).filter(ReportFlag.reporter_id == current_user.id)}
        if flagged_ids:
            community_reports = [r for r in community_reports if r["id"] not in flagged_ids]
        if my_contributed:
            own = {(c.pharmacy.name, (c.medication_name or "").lower(), (c.strength or "").lower(), c.status.value)
                   for c in my_contributed if c.pharmacy}
            community_reports = [
                r for r in community_reports
                if (r["pharmacy_name"], (r["medication_name"] or "").lower(), (r["strength"] or "").lower(), r["status"]) not in own
            ]
        # Copies, with trust_level recomputed so a cached entry never reports a stale label.
        results += [{**r, "trust_level": _trust_level(r["reported_at"])} for r in community_reports]

    # Filter by radius if coordinates provided
    if lat is not None and lng is not None:
        radius_km = radius_miles * 1.60934
        results = [
            r for r in results
            if r["latitude"] is not None and r["longitude"] is not None
            and _haversine_km(lat, lng, r["latitude"], r["longitude"]) <= radius_km
        ]

    return {
        "reports": sorted(results, key=lambda r: r["reported_at"], reverse=True),
        "community_locked": community_locked,
    }


@router.post("/report", status_code=201)
@limiter.limit("30/hour")
def submit_report(
    request: Request,
    body: ReportCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Per-account throttle on top of the per-IP limit. The report itself stores
    # no user reference; last_contribution_at and contribution_count are
    # per-user signals that don't link to any report.
    if current_user.last_contribution_at:
        since_last = utcnow() - ensure_utc(current_user.last_contribution_at)
        if since_last < timedelta(seconds=REPORT_MIN_INTERVAL_SECONDS):
            raise HTTPException(
                status_code=429,
                detail="You're reporting too quickly. Try again in a minute.",
            )

    fields = body.model_dump()
    if body.entry_method == "nudge" and not body.zip_code and body.pharmacy_address:
        # Places gives the app no ZIP; look it up so the report counts for its area.
        release_connection(db)
        geo = _geocode_address(body.pharmacy_address)
        if geo:
            fields["zip_code"] = geo["zip_code"]
    report = AvailabilityReport(source=ReportSource.community, **fields)
    db.add(report)
    result = record_contribution(db, current_user, report, CHANNEL_MANUAL)
    db.commit()
    db.refresh(report)
    notify_restock(report, db, exclude_user_id=current_user.id)
    send_contribution_events(current_user, result)
    return {**_report_response(report), "new_badges": visible_new_badges(current_user, result)}


@router.get("/area-stats")
@limiter.limit("60/hour")
def get_area_stats(
    request: Request,
    zip_code: str = Query(..., pattern=r"^\d{5}$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """How many community reports the named area containing zip_code has had
    (metro area, else county): the last 30 days and all time. Open to every
    signed-in user (it's the "your area is active" message, not give-to-get
    data). Small totals come back as 'fewer than N' so a count can't single
    anyone out. area is null for a ZIP we can't place."""
    area = area_for_zip(zip_code)
    if area is None:
        return {"area_code": None, "area_name": None, "last_30_days": None, "all_time": None}
    return {
        "area_code": area.code,
        "area_name": area.name,
        "last_30_days": present_count(area_counts(db, area, days=30)),
        "all_time": present_count(area_counts(db, area)),
    }


class FlagCreate(BaseModel):
    reason: Literal["wrong_or_outdated", "spam", "abusive"]


@router.post("/reports/{report_id}/flag", status_code=201)
@limiter.limit("30/hour")
def flag_report(
    request: Request,
    report_id: int,
    body: FlagCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Flag a community report. One flag per user per report; at
    REPORT_HIDE_THRESHOLD flags from different users the report is hidden from
    everyone until it is reviewed."""
    report = db.get(AvailabilityReport, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    if db.query(ReportFlag).filter_by(report_id=report_id, reporter_id=current_user.id).first():
        raise HTTPException(status_code=409, detail="You already flagged this report")
    db.add(ReportFlag(report_id=report_id, reporter_id=current_user.id, reason=body.reason))
    db.flush()
    count = db.query(ReportFlag).filter(ReportFlag.report_id == report_id).count()
    auto_hidden = False
    if count >= REPORT_HIDE_THRESHOLD and report.hidden_at is None:
        report.hidden_at = utcnow()
        if report.source == ReportSource.community:
            remove_from_area_tally(db, report)
        auto_hidden = True
    db.commit()
    if auto_hidden:
        map_community_cache.clear()  # moderation must show up for everyone now, not after the TTL
    # Visible in server logs and (at WARNING) Sentry breadcrumbs; the auto-hide
    # line is also sent to Sentry as a message so it surfaces without log access.
    logger.warning("report_flagged report_id=%s reason=%s flags=%s", report_id, body.reason, count)
    if auto_hidden:
        logger.warning("report_auto_hidden report_id=%s flags=%s -- needs review", report_id, count)
        try:
            import sentry_sdk
            sentry_sdk.capture_message(f"MedScout report {report_id} auto-hidden after {count} flags", level="warning")
        except Exception:
            pass
    return {"flagged": True, "hidden": report.hidden_at is not None}


@router.get("/heatmap")
def get_heatmap(
    medication_name: Optional[str] = Query(None),
    strength: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Give-to-get: blurred for non-contributors."""
    medication_name, strength = _norm(medication_name), _norm(strength)
    _promote_contributor(current_user, db)

    is_contributor = (
        current_user.subscription_tier in (SubscriptionTier.contributor, SubscriptionTier.premium)
    )
    if not is_contributor:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "contribute_required",
                "message": "Submit your fill status to unlock the regional map. Takes 10 seconds.",
            },
        )

    # Past the contributor gate the result is the same for everyone.
    def load_heatmap():
        cutoff = utcnow() - timedelta(days=30)
        q = db.query(AvailabilityReport).filter(
            AvailabilityReport.reported_at >= cutoff, AvailabilityReport.hidden_at.is_(None),
        )
        if medication_name:
            q = q.filter(AvailabilityReport.medication_name.icontains(medication_name, autoescape=True))
        if strength:
            q = q.filter(AvailabilityReport.strength.icontains(strength, autoescape=True))

        from collections import defaultdict
        zip_data = defaultdict(lambda: {"total": 0, "in_stock": 0})
        for r in q.all():
            if not r.zip_code:
                continue
            zip_data[r.zip_code]["total"] += 1
            if r.status == CallStatus.in_stock:
                zip_data[r.zip_code]["in_stock"] += 1

        return sorted([
            {
                "zip_code": z,
                "total_reports": d["total"],
                "in_stock_count": d["in_stock"],
                "fill_rate": round(d["in_stock"] / d["total"], 2) if d["total"] else 0,
            }
            for z, d in zip_data.items()
        ], key=lambda x: x["fill_rate"], reverse=True), None

    return heatmap_cache.get_or_load(
        (medication_name or "", strength or ""), load_heatmap,
        wait_timeout=CACHE_WAIT_SECONDS, on_wait=lambda: release_connection(db),
    )


@router.get("/shortage-status")
def get_shortage_status(
    medication_name: str = Query(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """National shortage status for a medication brand, ingested daily from
    openFDA. Not pharmacy-specific — see ShortageStatus model docstring."""
    def load():
        row = db.query(ShortageStatus).filter(
            ShortageStatus.medication_name == medication_name
        ).first()
        if not row:
            return None, None
        return {
            "medication_name": row.medication_name,
            "status": row.status,
            "detail": row.detail,
            "source": row.source,
            "updated_at": ensure_utc(row.updated_at),
        }, None

    return shortage_cache.get_or_load(
        medication_name, load, wait_timeout=CACHE_WAIT_SECONDS, on_wait=lambda: release_connection(db)
    )
