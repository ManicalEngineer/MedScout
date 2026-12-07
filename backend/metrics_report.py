"""The numbers behind GET /admin/metrics. Aggregates only."""
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta, timezone
from statistics import median

from sqlalchemy import func
from sqlalchemy.orm import Session

from metrics import FRESH_HOURS
from models import (
    AppEvent, AvailabilityReport, ReportSource, SearchStatsDaily, User, UserActivityDay,
)
from timeutil import ensure_utc, utcnow

FUNNEL_STEPS = ("signed_in", "search", "result_viewed", "report_completed")


def _ratio(n, d):
    return round(n / d, 3) if d else None


def _med(values):
    return round(median(values), 1) if values else None


def build(db: Session) -> dict:
    now = utcnow()
    today = now.date()
    d7, d30 = today - timedelta(days=6), today - timedelta(days=29)
    since30 = datetime.combine(d30, time.min, tzinfo=timezone.utc)

    S = SearchStatsDaily
    searches, zero, fresh = db.query(
        func.coalesce(func.sum(S.searches), 0), func.coalesce(func.sum(S.zero_results), 0),
        func.coalesce(func.sum(S.fresh_results), 0),
    ).filter(S.day >= d7).one()

    def search_breakdown(column):
        rows = db.query(
            column, func.sum(S.searches), func.sum(S.zero_results), func.sum(S.fresh_results),
        ).filter(S.day >= d30).group_by(column).order_by(func.sum(S.searches).desc()).limit(50).all()
        # "" is a search with no medication set, or no ZIP to place it.
        return [
            {"key": key or "unknown", "searches": int(n), "zero_results": int(z), "fresh_results": int(f)}
            for key, n, z, f in rows
        ]

    users = db.query(User.id, User.created_at, User.first_report_on, User.contribution_count).all()
    signup_day = {u.id: ensure_utc(u.created_at).date() for u in users}
    activity = db.query(UserActivityDay.user_id, UserActivityDay.day, UserActivityDay.reported).all()
    active_days = {(a.user_id, a.day) for a in activity}
    tracking_since = min((a.day for a in activity), default=None)
    wau = {a.user_id for a in activity if a.day >= d7}
    weekly_reporters = {a.user_id for a in activity if a.day >= d7 and a.reported}
    counts = sorted((u.contribution_count or 0 for u in users), reverse=True)

    retention = {}
    for n in (1, 7, 30):
        cohort = [
            uid for uid, day in signup_day.items()
            if tracking_since and day >= tracking_since and day + timedelta(days=n) < today
        ]
        back = sum((uid, signup_day[uid] + timedelta(days=n)) in active_days for uid in cohort)
        retention[f"d{n}"] = {"cohort": len(cohort), "returned": back, "rate": _ratio(back, len(cohort))}

    reports = db.query(
        AvailabilityReport.pharmacy_name, AvailabilityReport.pharmacy_address,
        AvailabilityReport.medication_name, AvailabilityReport.status,
        AvailabilityReport.entry_method, AvailabilityReport.reported_at,
    ).filter(
        AvailabilityReport.source == ReportSource.community, AvailabilityReport.hidden_at.is_(None),
    ).all()
    latest = {}
    per_day, entry, mix = Counter(), Counter(), defaultdict(Counter)
    for r in reports:
        at = ensure_utc(r.reported_at)
        key = (r.pharmacy_name.lower(), (r.pharmacy_address or "").lower())
        latest[key] = max(latest.get(key, at), at)
        if at >= since30:
            per_day[at.date().isoformat()] += 1
            entry[r.entry_method or "unknown"] += 1
            mix[r.medication_name.lower()][r.status.value] += 1

    gaps = db.query(S.medication_name, S.area_code, func.sum(S.searches).label("n")).filter(
        S.day >= d7
    ).group_by(S.medication_name, S.area_code).having(func.sum(S.fresh_results) == 0).order_by(
        func.sum(S.searches).desc()
    ).limit(20).all()

    events = db.query(AppEvent.install_id, AppEvent.name, AppEvent.value, AppEvent.day).filter(
        AppEvent.day >= d30
    ).all()
    installs = defaultdict(set)
    values = defaultdict(set)
    totals = Counter()
    for e in events:
        installs[e.name].add(e.install_id)
        totals[e.name] += 1
        if e.name in ("permission", "permission_prompted", "nudge_report_time"):
            key = e.value if e.name == "permission" else f"{e.name}:{e.value}"
            values[key].add(e.install_id)
            totals[key] += 1
        if e.name == "report_completed" and e.value == "nudge":
            totals["nudge_reports"] += 1
    funnel, reached = [], None
    for step in FUNNEL_STEPS:
        reached = installs[step] if reached is None else reached & installs[step]
        funnel.append({"step": step, "installs": len(reached)})
    all_installs = len({e.install_id for e in events})

    return {
        "tracking_since": tracking_since,
        "north_star": {
            "window_days": 7, "fresh_hours": FRESH_HOURS, "searches": int(searches),
            "fresh_coverage": _ratio(int(fresh), int(searches)),
            "zero_result_rate": _ratio(int(zero), int(searches)),
        },
        "demand_30d": {
            "by_medication": search_breakdown(S.medication_name),
            "by_area_code": search_breakdown(S.area_code),
        },
        "supply": {
            "signups_total": len(users),
            "reporters_ever": sum(c > 0 for c in counts),
            "reporter_rate": _ratio(sum(c > 0 for c in counts), len(users)),
            "unique_reporters_7d": len(weekly_reporters),
            "reports_per_day_30d": dict(sorted(per_day.items())),
            "reports_per_active_user_7d": _ratio(
                sum(n for d, n in per_day.items() if d >= d7.isoformat()), len(wau)),
            "median_days_to_first_report": _med(
                [(u.first_report_on - signup_day[u.id]).days for u in users if u.first_report_on]),
            "top1_share": _ratio(sum(counts[:1]), sum(counts)),
            "top3_share": _ratio(sum(counts[:3]), sum(counts)),
            "by_medication_30d": {m: dict(c) for m, c in sorted(mix.items())},
            "by_entry_method_30d": dict(entry),
        },
        "coverage": {
            "pharmacies_with_report_7d": sum(at.date() >= d7 for at in latest.values()),
            "median_latest_report_age_hours": _med(
                [(now - at).total_seconds() / 3600 for at in latest.values()]),
            "supply_gaps_7d": [
                {"medication": g.medication_name, "area_code": g.area_code, "searches": int(g.n)}
                for g in gaps
            ],
        },
        "growth": {
            "signups_7d": sum(d >= d7 for d in signup_day.values()),
            "signups_30d": sum(d >= d30 for d in signup_day.values()),
            "weekly_active_users": len(wau),
            "retention": retention,
        },
        "app_30d": {
            "installs": all_installs,
            "funnel": funnel,
            "report_started": totals["report_started"],
            "report_completed": totals["report_completed"],
            "sessions_per_install": _ratio(totals["app_open"], all_installs),
            "searches_per_install": _ratio(totals["search"], all_installs),
            "permissions": {
                k: len(v) for k, v in sorted(values.items()) if not k.startswith("nudge_")
            },
            "notification_opt_in_rate": _ratio(
                len(values["notifications:granted"]),
                len(set().union(*(v for k, v in values.items() if k.startswith("notifications:")))),
            ),
        },
        "nudge_30d": {
            "scheduled": totals["nudge_scheduled"],
            "left_early": totals["nudge_cancelled"],
            # iOS and Android don't tell a closed app that a notification appeared.
            "shown_estimate": max(totals["nudge_scheduled"] - totals["nudge_cancelled"], 0),
            "tapped": totals["nudge_tapped"],
            "reports": totals["nudge_reports"],
            "wrong_place": totals["nudge_wrong_place"],
            "dismissed_seen": totals["nudge_dismissed"],
            "time_to_report": {
                b: totals[f"nudge_report_time:{b}"]
                for b in ("under_five_min", "under_thirty_min", "under_two_hours", "over_two_hours")
            },
        },
    }
