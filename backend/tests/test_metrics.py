from datetime import timedelta

from conftest import register, make_pharmacy
from database import SessionLocal
from models import AppEvent, AvailabilityReport, SearchStatsDaily, User, UserActivityDay
from timeutil import utcnow

import metrics

INSTALL = "11111111-2222-3333-4444-555555555555"
SEARCH = {"latitude": 34.09, "longitude": -118.41, "medication_name": "Adderall", "zip_code": "90210"}


def _report(client, auth, **extra):
    pharmacy = make_pharmacy(client, auth)
    r = client.post("/api/v1/calls/", headers=auth, json={
        "pharmacy_id": pharmacy["id"], "status": "in_stock", "contribute_to_community": True,
        "medication_name": "Adderall", "strength": "20mg", **extra,
    })
    assert r.status_code == 201, r.text


def _event(client, auth, name, value=""):
    return client.post("/api/v1/analytics/events", headers=auth, json={
        "install_id": INSTALL, "name": name, "value": value, "platform": "ios", "app_version": "1.0.4",
    })


def test_report_records_entry_method_and_reporter_day(client, auth):
    _report(client, auth, entry_method="call")
    db = SessionLocal()
    assert db.query(AvailabilityReport).one().entry_method == "call"
    assert db.query(UserActivityDay).one().reported is True
    assert db.query(User).one().first_report_on == utcnow().date()


def test_search_tally_zero_then_fresh(client, auth):
    assert client.post("/api/v1/analytics/search", headers=auth, json=SEARCH).status_code == 204
    _report(client, auth)
    client.post("/api/v1/analytics/search", headers=auth, json=SEARCH)
    row = SessionLocal().query(SearchStatsDaily).one()
    assert (row.searches, row.zero_results, row.fresh_results) == (2, 1, 1)


def test_events_are_stored_without_the_account(client, auth):
    assert _event(client, auth, "app_open").status_code == 204
    assert _event(client, auth, "app_open").status_code == 204
    assert _event(client, auth, "made_up").status_code == 422
    db = SessionLocal()
    assert db.query(AppEvent).count() == 2
    assert "user_id" not in AppEvent.__table__.columns
    assert db.query(UserActivityDay).count() == 1


def test_prune_and_account_deletion_remove_activity(client, auth):
    _event(client, auth, "app_open")
    db = SessionLocal()
    metrics.prune(db, today=utcnow().date() + timedelta(days=metrics.RETENTION_DAYS + 1))
    assert db.query(UserActivityDay).count() == db.query(AppEvent).count() == 0
    _event(client, auth, "app_open")
    r = client.request("DELETE", "/api/v1/users/me", headers=auth, json={"password": "password123"})
    assert r.status_code == 204, r.text
    assert SessionLocal().query(UserActivityDay).count() == 0


def test_admin_metrics(client, auth, monkeypatch):
    monkeypatch.setenv("ADMIN_API_KEY", "k")
    _event(client, auth, "signed_in")
    _event(client, auth, "search")
    _event(client, auth, "permission", "location:granted")
    _report(client, auth, entry_method="manual")
    client.post("/api/v1/analytics/search", headers=auth, json=SEARCH)
    m = client.get("/api/v1/admin/metrics", headers={"X-Admin-Key": "k"}).json()
    assert m["north_star"]["fresh_coverage"] == 1.0
    assert m["supply"]["unique_reporters_7d"] == 1
    assert m["demand_30d"]["by_medication"] == [
        {"key": "adderall", "searches": 1, "zero_results": 0, "fresh_results": 1}]
    assert m["demand_30d"]["by_area_code"][0]["searches"] == 1
    assert m["supply"]["by_entry_method_30d"] == {"manual": 1}
    assert m["app_30d"]["funnel"][1] == {"step": "search", "installs": 1}
    assert m["app_30d"]["permissions"] == {"location:granted": 1}


def test_geofences_returns_config_and_nearest_first(client, auth, monkeypatch):
    import routers.pharmacies as ph
    monkeypatch.setenv("GOOGLE_PLACES_API_KEY", "k")
    place = lambda i, lat: {"place_id": i, "name": i, "vicinity": "1 Main St", "types": [], "lat": lat, "lng": -118.41}
    monkeypatch.setattr(ph, "_search_places", lambda *a: [place("far", 34.2), place("near", 34.09)])
    r = client.post("/api/v1/pharmacies/geofences", headers=auth, json={"latitude": 34.09, "longitude": -118.41})
    assert [p["place_id"] for p in r.json()["pharmacies"]] == ["near", "far"]
    assert r.json()["config"]["dwell_seconds"] == 180
    monkeypatch.setenv("NUDGE_ENABLED", "false")
    r = client.post("/api/v1/pharmacies/geofences", headers=auth, json={"latitude": 34.09, "longitude": -118.41})
    assert r.json()["pharmacies"] == []


def test_nudge_report_gets_zip_and_shows_in_metrics(client, auth, monkeypatch):
    import routers.availability as av
    monkeypatch.setenv("ADMIN_API_KEY", "k")
    monkeypatch.setattr(av, "_geocode_address", lambda a: {"zip_code": "90210"})
    r = client.post("/api/v1/availability/report", headers=auth, json={
        "pharmacy_name": "CVS", "pharmacy_address": "1 Main St", "latitude": 34.09, "longitude": -118.41,
        "medication_name": "Adderall", "strength": "20mg", "status": "in_stock", "entry_method": "nudge",
    })
    assert r.status_code == 201, r.text
    assert r.json()["zip_code"] == "90210"
    _event(client, auth, "nudge_scheduled")
    _event(client, auth, "report_completed", "nudge")
    assert _event(client, auth, "nudge_report_time", "under_five_min").status_code == 204
    n = client.get("/api/v1/admin/metrics", headers={"X-Admin-Key": "k"}).json()["nudge_30d"]
    assert (n["shown_estimate"], n["reports"], n["time_to_report"]["under_five_min"]) == (1, 1, 1)
