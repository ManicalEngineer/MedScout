"""First-party product metrics: activity days, app events and search tallies."""
from datetime import date, timedelta
from math import cos, radians
from typing import Optional

from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from areas import area_for_zip
from models import AppEvent, AvailabilityReport, SearchStatsDaily, UserActivityDay
from timeutil import ensure_utc, utcnow

RETENTION_DAYS = 90          # raw activity days and app events
FRESH_HOURS = 48             # a search is "fresh" if it finds a report this new
SEARCH_LOOKBACK_DAYS = 30    # nothing this recent nearby = zero-result search
SEARCH_RADIUS_MILES = 10


def _insert(db: Session):
    return postgresql.insert if db.get_bind().dialect.name == "postgresql" else sqlite.insert


def mark_active(db: Session, user_id: int, reported: bool = False) -> None:
    """Idempotent. Does not commit."""
    stmt = _insert(db)(UserActivityDay).values(user_id=user_id, day=utcnow().date(), reported=reported)
    keys = ["user_id", "day"]
    if reported:
        stmt = stmt.on_conflict_do_update(index_elements=keys, set_={"reported": True})
    else:
        stmt = stmt.on_conflict_do_nothing(index_elements=keys)
    db.execute(stmt)


def record_search(db: Session, lat: float, lng: float, medication_name: str,
                  strength: str, zip_code: Optional[str]) -> None:
    """Tally one search. The coordinates are used here and discarded. Does not commit."""
    now = utcnow()
    dlat = SEARCH_RADIUS_MILES / 69.0
    dlng = dlat / max(cos(radians(lat)), 0.01)
    q = db.query(AvailabilityReport.reported_at).filter(
        AvailabilityReport.reported_at >= now - timedelta(days=SEARCH_LOOKBACK_DAYS),
        AvailabilityReport.hidden_at.is_(None),
        AvailabilityReport.latitude.between(lat - dlat, lat + dlat),
        AvailabilityReport.longitude.between(lng - dlng, lng + dlng),
    )
    medication_name = medication_name.strip().lower()
    if medication_name:
        q = q.filter(AvailabilityReport.medication_name.icontains(medication_name, autoescape=True))
        if strength.strip():
            q = q.filter(AvailabilityReport.strength.icontains(strength.strip(), autoescape=True))
    newest = q.order_by(AvailabilityReport.reported_at.desc()).first()

    zero = int(newest is None)
    fresh = int(newest is not None and now - ensure_utc(newest[0]) < timedelta(hours=FRESH_HOURS))
    area = area_for_zip(zip_code) if zip_code else None
    stmt = _insert(db)(SearchStatsDaily).values(
        day=now.date(), area_code=area.code if area else "", medication_name=medication_name,
        searches=1, zero_results=zero, fresh_results=fresh,
    )
    db.execute(stmt.on_conflict_do_update(
        index_elements=["day", "area_code", "medication_name"],
        set_={
            "searches": SearchStatsDaily.searches + 1,
            "zero_results": SearchStatsDaily.zero_results + zero,
            "fresh_results": SearchStatsDaily.fresh_results + fresh,
        },
    ))


def prune(db: Session, today: Optional[date] = None) -> None:
    cutoff = (today or utcnow().date()) - timedelta(days=RETENTION_DAYS)
    db.query(UserActivityDay).filter(UserActivityDay.day < cutoff).delete(synchronize_session=False)
    db.query(AppEvent).filter(AppEvent.day < cutoff).delete(synchronize_session=False)
    db.commit()
