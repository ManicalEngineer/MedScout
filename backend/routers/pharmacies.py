from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from sqlalchemy import func, case
from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime, timedelta
from math import radians, cos, sin, asin, sqrt, exp
import logging
import os
import threading
import httpx

from database import get_db, release_connection
from cache_util import TTLCache, FlightTimeout
from models import Pharmacy, AvailabilityReport, CallStatus
from routers.auth import get_current_user
from models import User
from rate_limit import limiter, ip_key_func
import spend_guard
from timeutil import utcnow, ensure_utc, UTC_MIN
from loops import send_pharmacy_search_event

router = APIRouter()
logger = logging.getLogger(__name__)

COMMUNITY_REPORT_WINDOW_DAYS = 90  # only count reports from the last 90 days
PROXIMITY_MATCH_KM = 0.5           # max distance to consider two pharmacy records the same location


# --- Schemas ---

class PharmacyCreate(BaseModel):
    name: str
    phone: str
    address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    zip_code: Optional[str] = None
    sort_order: int = 0


class PharmacyUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    zip_code: Optional[str] = None
    is_vaulted: Optional[bool] = None
    sort_order: Optional[int] = None


def _geocode_address(address: str) -> Optional[dict]:
    """Geocode a street address via Google. Returns {latitude, longitude,
    zip_code} only for a confident match (status OK, not a partial match, with
    a postal code); otherwise None, so the pharmacy still saves but is left
    location-unverified. Every failure is logged with Google's status, never
    with the address (user-linked location data) or the key."""
    api_key = os.getenv("GOOGLE_PLACES_API_KEY", "")
    if not address or not address.strip():
        return None
    if not api_key:
        logger.error("geocode skipped: GOOGLE_PLACES_API_KEY is not set")
        return None
    try:
        resp = httpx.get(
            "https://maps.googleapis.com/maps/api/geocode/json",
            params={"address": address, "key": api_key},
            timeout=10,
        )
        resp.raise_for_status()
        body = resp.json()
    except httpx.TimeoutException:
        logger.warning("geocode failed status=TIMEOUT")
        return None
    except httpx.HTTPStatusError as e:
        logger.warning("geocode failed status=HTTP_%s", e.response.status_code)
        return None
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("geocode failed status=%s", type(e).__name__)
        return None

    status = body.get("status", "UNKNOWN")
    if status != "OK":
        # ZERO_RESULTS is a bad address; anything else (REQUEST_DENIED,
        # OVER_QUERY_LIMIT, INVALID_REQUEST, ...) is our problem, not the user's.
        level = logging.INFO if status == "ZERO_RESULTS" else logging.ERROR
        logger.log(level, "geocode failed status=%s error=%s", status, body.get("error_message", ""))
        return None
    results = body.get("results") or []
    if not results:
        logger.info("geocode failed status=OK_NO_RESULTS")
        return None
    result = results[0]
    if result.get("partial_match"):
        logger.info("geocode rejected status=PARTIAL_MATCH")
        return None
    loc = result.get("geometry", {}).get("location", {})
    zip_code = None
    for component in result.get("address_components", []):
        if "postal_code" in component.get("types", []):
            zip_code = component.get("short_name")
            break
    if loc.get("lat") is None or loc.get("lng") is None or not zip_code:
        logger.info("geocode rejected status=INCOMPLETE_RESULT")
        return None
    return {"latitude": loc["lat"], "longitude": loc["lng"], "zip_code": zip_code}


def _location_unverified(p: Pharmacy) -> bool:
    """A pharmacy whose location we couldn't confirm. Its call reports are still
    recorded, but carry no ZIP or coordinates, so they stay off the map and out
    of named-area totals."""
    return p.latitude is None or p.longitude is None or not p.zip_code


def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    R = 6371
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
    a = sin((lat2-lat1)/2)**2 + cos(lat1)*cos(lat2)*sin((lon2-lon1)/2)**2
    return 2 * R * asin(sqrt(a))


def _haversine_mi(lat1, lon1, lat2, lon2) -> float:
    return _haversine_km(lat1, lon1, lat2, lon2) * 0.621371


def _fetch_candidate_reports(
    medication_name: str,
    strength: str,
    db: Session,
) -> list:
    """
    Single query fetching every report matching this medication/strength within
    the community window, across ALL pharmacies. Called once per /pharmacies/
    list request rather than once per saved pharmacy — list_pharmacies() then
    does the per-pharmacy proximity match in Python against this shared list,
    which turns what used to be up to 2 DB round-trips per pharmacy into one.
    """
    cutoff = utcnow() - timedelta(days=COMMUNITY_REPORT_WINDOW_DAYS)
    return db.query(AvailabilityReport).filter(
        AvailabilityReport.reported_at >= cutoff,
        func.lower(AvailabilityReport.medication_name).contains(medication_name.lower(), autoescape=True),
        func.lower(AvailabilityReport.strength).contains(strength.lower(), autoescape=True),
    ).all()


def _community_stats(
    pharmacy: Pharmacy,
    candidate_reports: list,
) -> dict:
    """
    Match this pharmacy against the shared candidate_reports list (see
    _fetch_candidate_reports) and summarize.

    Matching strategy (in priority order):
      1. lat/lng proximity within PROXIMITY_MATCH_KM (most reliable)
      2. name (case-insensitive) + zip_code match

    Returns fill_rate, report_count, and a per-week breakdown for the Insights card.
    """
    # Prefer coordinate match; fall back to name+zip
    if pharmacy.latitude is not None and pharmacy.longitude is not None:
        reports = [
            r for r in candidate_reports
            if r.latitude is not None and r.longitude is not None
            and _haversine_km(pharmacy.latitude, pharmacy.longitude, r.latitude, r.longitude)
            <= PROXIMITY_MATCH_KM
        ]
        # Also include name+zip matches that lack coordinates
        if pharmacy.zip_code:
            no_coord = [
                r for r in candidate_reports
                if r.latitude is None
                and pharmacy.name.lower() in (r.pharmacy_name or "").lower()
                and r.zip_code == pharmacy.zip_code
            ]
            seen_ids = {r.id for r in reports}
            reports += [r for r in no_coord if r.id not in seen_ids]
    elif pharmacy.zip_code:
        reports = [
            r for r in candidate_reports
            if pharmacy.name.lower() in (r.pharmacy_name or "").lower()
            and r.zip_code == pharmacy.zip_code
        ]
    else:
        reports = []

    if not reports:
        return {
            "community_fill_rate": None, "community_report_count": 0,
            "weekly_fill_rates": [], "last_report_at": None, "reliability_score": 0.0,
        }

    now = utcnow()
    total = len(reports)
    in_stock = sum(1 for r in reports if r.status == CallStatus.in_stock)
    fill_rate = round(in_stock / total, 2)

    # Most recent report timestamp
    last_report_at = max(ensure_utc(r.reported_at) for r in reports)

    # Reliability score: exponential decay on age so fresh data always dominates.
    # decay=0.1/hr → 24h-old report weighs 9% of a fresh one; 48h weighs <1%.
    # Report count is a tiebreaker within the same freshness tier.
    hours_old = (now - last_report_at).total_seconds() / 3600
    reliability_score = round(total * exp(-0.1 * hours_old), 4)

    # Weekly breakdown for "had stock X of last 4 weeks" insight
    weekly = []
    for week_offset in range(4):
        week_start = now - timedelta(weeks=week_offset + 1)
        week_end = now - timedelta(weeks=week_offset)
        week_reports = [r for r in reports if week_start <= ensure_utc(r.reported_at) <= week_end]
        had_stock = any(r.status == CallStatus.in_stock for r in week_reports)
        weekly.append({"week_offset": week_offset + 1, "had_stock": had_stock, "report_count": len(week_reports)})

    weeks_with_stock = sum(1 for w in weekly if w["had_stock"] and w["report_count"] > 0)
    weeks_with_data = sum(1 for w in weekly if w["report_count"] > 0)

    return {
        "community_fill_rate": fill_rate,
        "community_report_count": total,
        "weekly_fill_rates": weekly,
        "last_report_at": last_report_at.isoformat(),
        "reliability_score": reliability_score,
        "insight": (
            f"Had stock {weeks_with_stock} of the last {weeks_with_data} week{'' if weeks_with_data == 1 else 's'}"
            if weeks_with_data > 0 else None
        ),
    }


def _pharmacy_response(
    p: Pharmacy,
    community: dict,
    user_lat=None,
    user_lng=None,
) -> dict:
    last = p.last_call
    distance_miles = None
    if user_lat is not None and user_lng is not None and p.latitude is not None and p.longitude is not None:
        distance_miles = round(_haversine_mi(user_lat, user_lng, p.latitude, p.longitude), 1)
    return {
        "id": p.id,
        "name": p.name,
        "phone": p.phone,
        "address": p.address,
        "latitude": p.latitude,
        "longitude": p.longitude,
        "zip_code": p.zip_code,
        "location_unverified": _location_unverified(p),
        "is_vaulted": p.is_vaulted,
        "sort_order": p.sort_order,
        "last_call_status": last.status.value if last else None,
        "last_call_date": last.called_at if last else None,
        "last_call_expected_date": last.expected_restock_date if last else None,
        "distance_miles": distance_miles,
        "community_fill_rate": community["community_fill_rate"],
        "community_report_count": community["community_report_count"],
        "weekly_fill_rates": community["weekly_fill_rates"],
        "last_report_at": community.get("last_report_at"),
        "reliability_score": community.get("reliability_score", 0.0),
        "insight": community.get("insight"),
    }


# --- Routes ---

@router.get("/")
def list_pharmacies(
    sort_by: str = Query("manual", description="manual | proximity | last_called | community_fill_rate"),
    lat: Optional[float] = Query(None),
    lng: Optional[float] = Query(None),
    medication_name: Optional[str] = Query(None, description="Filter community reports by medication"),
    strength: Optional[str] = Query(None, description="Filter community reports by strength"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Medication profiles are now stored on-device; callers provide the
    # medication and strength explicitly for community lookup.
    med_name = medication_name or ""
    med_strength = strength or ""

    pharmacies = current_user.pharmacies
    candidate_reports = _fetch_candidate_reports(med_name, med_strength, db) if med_name else []
    empty_community = {"community_fill_rate": None, "community_report_count": 0, "weekly_fill_rates": [], "last_report_at": None, "reliability_score": 0.0, "insight": None}
    items = []
    for p in pharmacies:
        community = _community_stats(p, candidate_reports) if med_name else empty_community
        items.append(_pharmacy_response(p, community, lat, lng))

    if sort_by == "proximity":
        if lat is None or lng is None:
            raise HTTPException(status_code=400, detail="lat and lng required for proximity sort")
        items.sort(key=lambda p: p["distance_miles"] if p["distance_miles"] is not None else 9999)
    elif sort_by == "last_called":
        items.sort(key=lambda p: ensure_utc(p["last_call_date"]) or UTC_MIN, reverse=True)
    elif sort_by == "community_fill_rate":
        items.sort(
            key=lambda p: p["community_fill_rate"] if p["community_fill_rate"] is not None else -1,
            reverse=True,
        )
    else:
        items.sort(key=lambda p: p["sort_order"])

    return items


@router.post("/", status_code=201)
@limiter.limit("60/hour")
def create_pharmacy(
    request: Request,
    body: PharmacyCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    data = body.model_dump()
    user_id = current_user.id
    if data.get("address") is not None:
        data["address"] = data["address"].strip() or None
    geocode_status = "provided"
    if data.get("latitude") is None or data.get("longitude") is None:
        if not data.get("address"):
            geocode_status = "no_address"
        else:
            release_connection(db)  # don't hold a DB connection across the Google call
            geocoded = _geocode_address(data["address"])
            if geocoded:
                geocode_status = "ok"
                data["latitude"] = geocoded["latitude"]
                data["longitude"] = geocoded["longitude"]
                if not data.get("zip_code"):
                    data["zip_code"] = geocoded["zip_code"]
            else:
                # Never a 422: the user can still call this pharmacy. The app
                # offers "Search nearby" / "Edit address" from location_unverified.
                geocode_status = "failed"
    pharmacy = Pharmacy(**data, user_id=user_id)
    db.add(pharmacy)
    db.commit()
    db.refresh(pharmacy)
    empty_community = {"community_fill_rate": None, "community_report_count": 0, "weekly_fill_rates": [], "last_report_at": None, "reliability_score": 0.0, "insight": None}
    return {**_pharmacy_response(pharmacy, empty_community), "geocode_status": geocode_status}


# Google Places lookups for /nearby are coalesced by a coarse grid cell:
# concurrent requests for the same cell share ONE Google call. 0.005 degrees is
# about 555 m of latitude (~425 m of longitude at 40N). The search is made from
# the cell CENTRE so everyone in a cell gets the same candidate list; distances
# are still computed from each user's real position. Google returns at most 20
# places, so a pharmacy at the edge of that list can appear or vanish depending
# on which side of a cell line you stand.
#
# Retention is OFF by default: PLACES_CACHE_TTL_SECONDS=0 means nothing from a
# Google response is kept once the in-flight call completes. A positive value
# turns on caching of successful responses (never failures) and must be set
# deliberately in the environment.
PLACES_GRID_DEGREES = 0.005
PLACES_TIMEOUT = 5                 # per-phase httpx timeout (connect/read/write/pool)
PLACES_TOTAL_DEADLINE = 6.0        # hard cap on the whole Google call, however it dribbles in
PLACES_WAITER_TIMEOUT = 8.0        # > the deadline: a waiter outlasts a leader that behaves
PLACES_UNAVAILABLE = "Pharmacy search is temporarily unavailable. Please try again in a minute."
PLACES_BUSY = "Pharmacy search is busy right now. Please try again in a few seconds."
PLACES_BUSY_RETRY_AFTER = 5
_places_cache = TTLCache("places_nearby", maxsize=2000, ttl=0)

# Google types that are not pharmacies but get tagged as one (e.g. vets).
_PLACES_EXCLUDED_TYPES = {"veterinary_care"}


def _places_cache_ttl() -> int:
    try:
        return max(0, int(os.getenv("PLACES_CACHE_TTL_SECONDS", "0")))
    except ValueError:
        return 0


def _slim_place(r: dict) -> dict:
    """Only what /nearby uses. Ratings, opening hours, photos and everything else
    in Google's response are dropped here and never leave this function."""
    loc = r.get("geometry", {}).get("location", {})
    return {
        "place_id": r["place_id"],
        "name": r.get("name", ""),
        "vicinity": r.get("vicinity", ""),
        "types": r.get("types", []),
        "lat": loc.get("lat"),
        "lng": loc.get("lng"),
    }


def _load_places_nearby(api_key: str, center_lat: float, center_lng: float, radius_meters: int):
    """Returns (("ok", [slim places]) | ("err", None) | ("busy", retry_after_s), ttl).
    Never raises. Only the one caller that actually goes to Google runs this, so
    the guards below count real outbound calls, not coalesced waiters.
    Failures and refusals always get ttl 0: they are never retained."""
    # Guard 1: cap on concurrent in-flight Google calls. Never queues.
    if not spend_guard.places_concurrency.try_acquire(spend_guard.env_int("PLACES_MAX_CONCURRENT", 8)):
        spend_guard.trip_log.trip("concurrency", f"in_flight={spend_guard.places_concurrency.in_flight}")
        return ("busy", PLACES_BUSY_RETRY_AFTER), 0
    # From here the slot belongs to the worker thread, which releases it when the
    # HTTP call really ends (even if we stop waiting for it), so the cap counts
    # real in-flight calls.
    try:
        # Guard 2: process-wide hourly ceiling; a call is counted when it is about to be made.
        limit = spend_guard.env_int("PLACES_MAX_CALLS_PER_HOUR", 3000)
        ok, wait = spend_guard.places_ceiling.try_acquire(limit)
        if not ok:
            spend_guard.trip_log.trip("hourly_ceiling", f"limit={limit} retry_after={wait}")
            spend_guard.places_concurrency.release()
            return ("busy", wait), 0
    except BaseException:
        spend_guard.places_concurrency.release()
        raise

    box: dict = {}
    finished = threading.Event()

    def call_google():
        try:
            box["resp"] = httpx.get(
                "https://maps.googleapis.com/maps/api/place/nearbysearch/json",
                params={"location": f"{center_lat},{center_lng}", "radius": radius_meters, "type": "pharmacy", "key": api_key},
                timeout=PLACES_TIMEOUT,
            )
        except BaseException as e:  # noqa: BLE001 - reported to the waiting caller
            box["exc"] = e
        finally:
            spend_guard.places_concurrency.release()
            finished.set()

    try:
        threading.Thread(target=call_google, daemon=True, name="places-call").start()
    except BaseException:
        spend_guard.places_concurrency.release()
        raise
    # per-phase timeouts alone don't bound a response that trickles in, so the
    # caller stops waiting after a fixed total, whatever the worker is doing.
    if not finished.wait(PLACES_TOTAL_DEADLINE):
        logger.warning("places nearby: no complete response within %.1fs (deadline)", PLACES_TOTAL_DEADLINE)
        return ("err", None), 0
    try:
        if "exc" in box:
            raise box["exc"]
        resp = box["resp"]
        if resp.status_code != 200:
            logger.warning("places nearby: HTTP %s", resp.status_code)
            return ("err", None), 0
        # Places API (legacy) always returns HTTP 200, even on failure; the real
        # outcome is in "status". ZERO_RESULTS is a legitimate empty answer;
        # anything else (bad/restricted key, quota, billing) is an error.
        body = resp.json()
        status = body.get("status")
        if status not in ("OK", "ZERO_RESULTS"):
            logger.warning("places nearby: status=%s message=%s", status, body.get("error_message"))
            return ("err", None), 0
        return ("ok", [_slim_place(r) for r in body.get("results", [])]), _places_cache_ttl()
    except Exception as e:  # noqa: BLE001 - this loader promises to return, never raise; ("err") becomes a 503
        logger.warning("places nearby: %s", type(e).__name__)
        return ("err", None), 0


def _search_places(api_key: str, lat: float, lng: float, radius_meters: int) -> list[dict]:
    """Slim Google Places results near a point, through the shared cache and
    spend guards. Raises 503 when unavailable. Release the DB connection first."""
    radius = max(500, min(radius_meters, 50000))  # Google's cap is 50 km
    gi, gj = round(lat / PLACES_GRID_DEGREES), round(lng / PLACES_GRID_DEGREES)
    key = (gi, gj, radius, "pharmacy")
    try:
        kind, results = _places_cache.get_or_load(
            key,
            lambda: _load_places_nearby(api_key, round(gi * PLACES_GRID_DEGREES, 6), round(gj * PLACES_GRID_DEGREES, 6), radius),
            wait_timeout=PLACES_WAITER_TIMEOUT,
            on_timeout="raise",
        )
    except FlightTimeout:
        logger.warning("places nearby: waiter gave up after %.1fs", PLACES_WAITER_TIMEOUT)
        raise HTTPException(status_code=503, detail=PLACES_UNAVAILABLE, headers={"Retry-After": str(PLACES_BUSY_RETRY_AFTER)})
    if kind == "busy":
        raise HTTPException(status_code=503, detail=PLACES_BUSY, headers={"Retry-After": str(max(1, int(results)))})
    if kind != "ok":
        raise HTTPException(status_code=503, detail=PLACES_UNAVAILABLE)

    return [r for r in results if not _PLACES_EXCLUDED_TYPES & set(r["types"])]


@router.get("/nearby")
@limiter.limit("60/hour")
@limiter.limit("200/hour", key_func=ip_key_func)  # second limit by network address, on top of per user
def nearby_pharmacies(
    request: Request,
    lat: float = Query(..., ge=-90, le=90, allow_inf_nan=False),
    lng: float = Query(..., ge=-180, le=180, allow_inf_nan=False),
    radius_meters: int = Query(8000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return candidate pharmacies near the given coordinates via Google Places.

    lat must be in [-90, 90] and lng in [-180, 180] and finite, otherwise 422.
    radius_meters is not rejected when out of range: it is clamped to
    [500, 50000] (Google's maximum is 50 km), so asking for 100 m searches 500 m
    and asking for 200 km searches 50 km. The clamped value is what keys the
    shared Google call.
    """
    api_key = os.getenv("GOOGLE_PLACES_API_KEY", "")
    if not api_key:
        raise HTTPException(status_code=503, detail={"code": "no_places_key", "message": "Pharmacy discovery not configured."})

    # Copy what we need, then give the DB connection back before the Google call.
    already_saved = {p.name.lower() for p in current_user.pharmacies}
    email = current_user.email
    release_connection(db)

    results = _search_places(api_key, lat, lng, radius_meters)

    candidates = []
    for r in results:
        candidates.append({
            "place_id": r["place_id"],
            "name": r["name"],
            "address": r["vicinity"],
            "latitude": r["lat"],
            "longitude": r["lng"],
            "distance_miles": round(
                _haversine_mi(lat, lng, r["lat"], r["lng"]), 1
            ) if r["lat"] is not None and r["lng"] is not None else None,
            "already_saved": r["name"].lower() in already_saved,
        })

    candidates.sort(key=lambda c: c["distance_miles"] or 9999)
    # No medication/zipCode here by design — this app's search is GPS + Google
    # Places (see AddPharmacyScreen), never a typed medication/zip combo.
    send_pharmacy_search_event(email, len(candidates))
    return candidates


class GeofenceQuery(BaseModel):
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)


def _nudge_config() -> dict:
    """Server-side tuning for the report reminder; no app release needed."""
    return {
        "enabled": os.getenv("NUDGE_ENABLED", "true").lower() == "true",
        "dwell_seconds": spend_guard.env_int("NUDGE_DWELL_SECONDS", 180),
        "radius_meters": spend_guard.env_int("NUDGE_RADIUS_METERS", 125),
        "cooldown_days": spend_guard.env_int("NUDGE_COOLDOWN_DAYS", 7),
        # No reminder while every tracked medication was filled fewer than this many days ago.
        "refill_quiet_days": spend_guard.env_int("NUDGE_REFILL_QUIET_DAYS", 23),
        "quiet_start": spend_guard.env_int("NUDGE_QUIET_START", 21),
        "quiet_end": spend_guard.env_int("NUDGE_QUIET_END", 8),
    }


@router.post("/geofences")
@limiter.limit("30/hour")
@limiter.limit("100/hour", key_func=ip_key_func)
def geofence_pharmacies(
    request: Request,
    body: GeofenceQuery,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Pharmacies for the app to watch on-device, plus reminder settings. A POST
    so coordinates stay out of access logs; they are not stored. Unlike /nearby
    this runs in the background, so it is not counted as a search."""
    config = _nudge_config()
    api_key = os.getenv("GOOGLE_PLACES_API_KEY", "")
    release_connection(db)
    if not config["enabled"]:
        return {"config": config, "pharmacies": []}
    if not api_key:
        raise HTTPException(status_code=503, detail={"code": "no_places_key", "message": "Pharmacy discovery not configured."})
    pharmacies = [
        {"place_id": r["place_id"], "name": r["name"], "address": r["vicinity"],
         "latitude": r["lat"], "longitude": r["lng"]}
        for r in _search_places(api_key, body.latitude, body.longitude, 8000)
        if r["lat"] is not None and r["lng"] is not None
    ]
    pharmacies.sort(key=lambda p: _haversine_km(body.latitude, body.longitude, p["latitude"], p["longitude"]))
    return {"config": config, "pharmacies": pharmacies}


class AddFromPlaceBody(BaseModel):
    place_id: str
    is_vaulted: bool = False


@router.post("/from-place", status_code=201)
@limiter.limit("60/hour")
def add_pharmacy_from_place(
    request: Request,
    body: AddFromPlaceBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Fetch full details from Google Places and create a pharmacy record."""
    api_key = os.getenv("GOOGLE_PLACES_API_KEY", "")
    if not api_key:
        raise HTTPException(status_code=503, detail={"code": "no_places_key"})

    user_id = current_user.id
    release_connection(db)  # don't hold a DB connection across the Google call
    resp = httpx.get(
        "https://maps.googleapis.com/maps/api/place/details/json",
        params={
            "place_id": body.place_id,
            "fields": "name,formatted_phone_number,formatted_address,geometry,address_components",
            "key": api_key,
        },
        timeout=10,
    )
    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail="Places API error")

    place_data = resp.json()
    status = place_data.get("status")
    if status != "OK":
        raise HTTPException(
            status_code=502,
            detail={"code": "places_api_error", "status": status, "message": place_data.get("error_message")},
        )

    result = place_data.get("result", {})
    loc = result.get("geometry", {}).get("location", {})

    zip_code = None
    for component in result.get("address_components", []):
        if "postal_code" in component.get("types", []):
            zip_code = component["short_name"]
            break

    phone = result.get("formatted_phone_number", "")
    if not phone:
        raise HTTPException(status_code=422, detail="No phone number found for this pharmacy.")

    pharmacy = Pharmacy(
        user_id=user_id,
        name=result.get("name", ""),
        phone=phone,
        address=result.get("formatted_address", ""),
        latitude=loc.get("lat"),
        longitude=loc.get("lng"),
        zip_code=zip_code,
        is_vaulted=body.is_vaulted,
    )
    db.add(pharmacy)
    db.commit()
    db.refresh(pharmacy)
    empty_community = {"community_fill_rate": None, "community_report_count": 0, "weekly_fill_rates": [], "last_report_at": None, "reliability_score": 0.0, "insight": None}
    return _pharmacy_response(pharmacy, empty_community)


@router.patch("/{pharmacy_id}")
@limiter.limit("60/hour")
def update_pharmacy(
    request: Request,
    pharmacy_id: int,
    body: PharmacyUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pharmacy = db.query(Pharmacy).filter(
        Pharmacy.id == pharmacy_id, Pharmacy.user_id == current_user.id
    ).first()
    if not pharmacy:
        raise HTTPException(status_code=404, detail="Pharmacy not found")
    updates = body.model_dump(exclude_none=True)
    address_changed = "address" in updates and updates["address"] != pharmacy.address
    needs_coords = pharmacy.latitude is None or pharmacy.longitude is None
    geocode_status = None  # None: no geocode attempted on this update
    if updates.get("address") and (address_changed or needs_coords) and "latitude" not in updates and "longitude" not in updates:
        release_connection(db)  # no pending writes yet; setattr below reloads the row
        geocoded = _geocode_address(updates["address"])
        if geocoded:
            geocode_status = "ok"
            updates["latitude"] = geocoded["latitude"]
            updates["longitude"] = geocoded["longitude"]
            if "zip_code" not in updates:
                updates["zip_code"] = geocoded["zip_code"]
        else:
            geocode_status = "failed"
    for field, value in updates.items():
        setattr(pharmacy, field, value)
    db.commit()
    db.refresh(pharmacy)
    empty_community = {"community_fill_rate": None, "community_report_count": 0, "weekly_fill_rates": [], "last_report_at": None, "reliability_score": 0.0, "insight": None}
    return {**_pharmacy_response(pharmacy, empty_community), "geocode_status": geocode_status}


@router.delete("/{pharmacy_id}", status_code=204)
@limiter.limit("60/hour")
def delete_pharmacy(
    request: Request,
    pharmacy_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pharmacy = db.query(Pharmacy).filter(
        Pharmacy.id == pharmacy_id, Pharmacy.user_id == current_user.id
    ).first()
    if not pharmacy:
        raise HTTPException(status_code=404, detail="Pharmacy not found")
    db.delete(pharmacy)
    db.commit()


@router.post("/{pharmacy_id}/vault", status_code=200)
@limiter.limit("60/hour")
def toggle_vault(
    request: Request,
    pharmacy_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pharmacy = db.query(Pharmacy).filter(
        Pharmacy.id == pharmacy_id, Pharmacy.user_id == current_user.id
    ).first()
    if not pharmacy:
        raise HTTPException(status_code=404, detail="Pharmacy not found")
    pharmacy.is_vaulted = not pharmacy.is_vaulted
    db.commit()
    return {"is_vaulted": pharmacy.is_vaulted}
