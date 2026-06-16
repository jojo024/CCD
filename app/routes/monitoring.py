"""
Monitoring and health API.

GET /api/monitoring/events/{ip}          — recent state events for one camera
GET /api/monitoring/uptime               — uptime % per camera (?period=24h|7d|30d)
GET /api/monitoring/worst-cameras        — cameras ranked by lowest uptime
GET /api/monitoring/most-used            — cameras ranked by PGM tally-on time
GET /api/monitoring/timeline             — all events across fleet, newest first
GET /api/monitoring/fleet                — summary stats for the dashboard header
"""

import csv
import io
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlmodel import select, col, delete

from app.db import get_session
from app.db_models import CameraEvent
from app.routes.auth import require_admin
import app.state as state

router = APIRouter(prefix="/api/monitoring")


# ── Item 9: Pre-show readiness check ─────────────────────────────────────────

@router.get("/readiness")
def readiness_check():
    """
    Returns cameras that are active + not in maintenance but currently offline.
    {"ready": bool, "offline_count": int, "offline": [{ip, number, location}]}
    """
    offline = []
    for loc, cams in state.location_map.items():
        for cam in cams:
            if cam.get("maintenance"):
                continue
            ip = cam["url"]
            if state.camera_status_cache.get(ip, {}).get("status") != "online":
                offline.append({
                    "ip": ip,
                    "number": cam.get("number", ""),
                    "location": loc,
                })
    return {"ready": len(offline) == 0, "offline_count": len(offline), "offline": offline}

_PERIODS = {"24h": 86400, "7d": 604800, "30d": 2592000}


def _since(period: str) -> float:
    return time.time() - _PERIODS.get(period, 86400)


# ── Per-camera event history ──────────────────────────────────────────────────

@router.get("/events/{ip}")
def camera_events(ip: str, limit: int = Query(default=50, le=500)):
    """Most recent state events for one camera, newest first."""
    with get_session() as session:
        rows = session.exec(
            select(CameraEvent)
            .where(CameraEvent.ip == ip)
            .order_by(col(CameraEvent.ts).desc())
            .limit(limit)
        ).all()
    return [
        {"event_type": r.event_type, "ts": r.ts,
         "ts_human": datetime.fromtimestamp(r.ts, tz=timezone.utc).isoformat(),
         "extra": r.extra}
        for r in rows
    ]


# ── Fleet timeline ────────────────────────────────────────────────────────────

@router.get("/timeline")
def event_timeline(hours: int = Query(default=24, le=168), limit: int = Query(default=200, le=1000)):
    """All camera events in the last N hours, newest first."""
    since = time.time() - hours * 3600
    with get_session() as session:
        rows = session.exec(
            select(CameraEvent)
            .where(CameraEvent.ts >= since)
            .order_by(col(CameraEvent.ts).desc())
            .limit(limit)
        ).all()

    # Enrich with camera metadata
    cam_meta: dict[str, dict] = {}
    for cams in state.location_map.values():
        for cam in cams:
            cam_meta[cam["url"]] = {"number": cam.get("number", ""), "location": cam.get("location", "")}

    return [
        {
            "ip": r.ip,
            "number": cam_meta.get(r.ip, {}).get("number", ""),
            "location": cam_meta.get(r.ip, {}).get("location", ""),
            "event_type": r.event_type,
            "ts": r.ts,
            "ts_human": datetime.fromtimestamp(r.ts, tz=timezone.utc).isoformat(),
            "extra": r.extra,
        }
        for r in rows
    ]


# ── Uptime ────────────────────────────────────────────────────────────────────

def _compute_uptime(ip: str, rows: list[CameraEvent], since: float, now: float) -> dict:
    """
    Calculate uptime % for one camera from its sorted (asc) online/offline events.
    Handles: open-ended intervals, events before `since`, cameras with no events.
    """
    online_ms = 0.0
    # Walk events chronologically; infer state at window start from first event type
    prev_ts = since
    current_online: bool | None = None

    for r in rows:
        if r.event_type not in ("online", "offline"):
            continue
        ts = max(r.ts, since)
        if current_online is True:
            online_ms += ts - prev_ts
        current_online = r.event_type == "online"
        prev_ts = ts

    # Close open interval up to now
    if current_online is True:
        online_ms += now - prev_ts

    total = now - since
    pct = (online_ms / total * 100) if total > 0 else 0

    # Count incidents (transitions to offline)
    incidents = sum(1 for r in rows if r.event_type == "offline")
    last_offline = next((r.ts for r in reversed(rows) if r.event_type == "offline"), None)

    return {
        "uptime_pct": round(pct, 1),
        "online_seconds": round(online_ms),
        "incidents": incidents,
        "last_offline": last_offline,
    }


@router.get("/uptime")
def uptime(period: str = Query(default="24h")):
    """Uptime % for every camera over the requested period."""
    since = _since(period)
    now = time.time()

    with get_session() as session:
        rows = session.exec(
            select(CameraEvent)
            .where(CameraEvent.ts >= since)
            .where(col(CameraEvent.event_type).in_(["online", "offline"]))
            .order_by(col(CameraEvent.ts).asc())
        ).all()

    # Group by IP
    by_ip: dict[str, list[CameraEvent]] = {}
    for r in rows:
        by_ip.setdefault(r.ip, []).append(r)

    # Enrich with camera metadata
    cam_meta: dict[str, dict] = {}
    for cams in state.location_map.values():
        for cam in cams:
            cam_meta[cam["url"]] = {"number": cam.get("number", ""), "location": cam.get("location", "")}

    result = []
    for ip, cam_rows in by_ip.items():
        stats = _compute_uptime(ip, cam_rows, since, now)
        stats["ip"] = ip
        stats["number"] = cam_meta.get(ip, {}).get("number", "")
        stats["location"] = cam_meta.get(ip, {}).get("location", "")
        # Current status
        stats["current_status"] = state.camera_status_cache.get(ip, {}).get("status", "unknown")
        result.append(stats)

    return sorted(result, key=lambda x: x["uptime_pct"])


# ── Worst cameras ─────────────────────────────────────────────────────────────

@router.get("/worst-cameras")
def worst_cameras(period: str = Query(default="24h"), limit: int = Query(default=20, le=100)):
    """Cameras with the lowest uptime, sorted worst-first."""
    all_uptime = uptime(period=period)
    return all_uptime[:limit]


# ── Most used (by PGM tally time) ────────────────────────────────────────────

@router.get("/most-used")
def most_used(period: str = Query(default="7d"), limit: int = Query(default=20, le=100)):
    """
    Cameras ranked by total time on PGM tally, descending.
    Pairs tally_pgm_on / tally_pgm_off events; an open interval (still on-air)
    is closed against current time.
    """
    since = _since(period)
    now = time.time()

    with get_session() as session:
        rows = session.exec(
            select(CameraEvent)
            .where(CameraEvent.ts >= since)
            .where(col(CameraEvent.event_type).in_(["tally_pgm_on", "tally_pgm_off"]))
            .order_by(col(CameraEvent.ts).asc())
        ).all()

    # Accumulate PGM-on duration per IP
    pgm_on_start: dict[str, float] = {}
    pgm_seconds: dict[str, float] = {}
    pgm_count: dict[str, int] = {}

    for r in rows:
        ip = r.ip
        if r.event_type == "tally_pgm_on":
            pgm_on_start[ip] = r.ts
            pgm_count[ip] = pgm_count.get(ip, 0) + 1
        elif r.event_type == "tally_pgm_off" and ip in pgm_on_start:
            pgm_seconds[ip] = pgm_seconds.get(ip, 0) + (r.ts - pgm_on_start.pop(ip))

    # Close open intervals (camera still on air)
    for ip, start in pgm_on_start.items():
        pgm_seconds[ip] = pgm_seconds.get(ip, 0) + (now - start)

    # Also count PVW time from a separate query
    with get_session() as session:
        pvw_rows = session.exec(
            select(CameraEvent)
            .where(CameraEvent.ts >= since)
            .where(col(CameraEvent.event_type).in_(["tally_pvw_on", "tally_pvw_off"]))
            .order_by(col(CameraEvent.ts).asc())
        ).all()

    pvw_on_start: dict[str, float] = {}
    pvw_seconds: dict[str, float] = {}
    for r in pvw_rows:
        ip = r.ip
        if r.event_type == "tally_pvw_on":
            pvw_on_start[ip] = r.ts
        elif r.event_type == "tally_pvw_off" and ip in pvw_on_start:
            pvw_seconds[ip] = pvw_seconds.get(ip, 0) + (r.ts - pvw_on_start.pop(ip))
    for ip, start in pvw_on_start.items():
        pvw_seconds[ip] = pvw_seconds.get(ip, 0) + (now - start)

    # Merge all known IPs
    cam_meta: dict[str, dict] = {}
    for cams in state.location_map.values():
        for cam in cams:
            cam_meta[cam["url"]] = {"number": cam.get("number", ""), "location": cam.get("location", "")}

    all_ips = set(pgm_seconds) | set(pvw_seconds)
    result = []
    for ip in all_ips:
        pgm_s = pgm_seconds.get(ip, 0)
        pvw_s = pvw_seconds.get(ip, 0)
        result.append({
            "ip": ip,
            "number": cam_meta.get(ip, {}).get("number", ""),
            "location": cam_meta.get(ip, {}).get("location", ""),
            "pgm_seconds": round(pgm_s),
            "pvw_seconds": round(pvw_s),
            "pgm_count": pgm_count.get(ip, 0),
            "pgm_time_human": _fmt_duration(pgm_s),
            "pvw_time_human": _fmt_duration(pvw_s),
        })

    result.sort(key=lambda x: x["pgm_seconds"], reverse=True)
    return result[:limit]


# ── Fleet summary ─────────────────────────────────────────────────────────────

@router.get("/fleet")
def fleet_summary(period: str = Query(default="24h")):
    """High-level stats for the monitoring dashboard header."""
    since = _since(period)
    now = time.time()

    online_count = sum(
        1 for d in state.camera_status_cache.values()
        if d.get("status") == "online"
    )
    total_count = sum(len(cams) for cams in state.location_map.values())
    offline_count = total_count - online_count

    latencies = [
        d["latency"] for d in state.camera_status_cache.values()
        if d.get("status") == "online" and d.get("latency") is not None
    ]
    mean_latency = round(sum(latencies) / len(latencies)) if latencies else None

    with get_session() as session:
        incidents_today = session.exec(
            select(CameraEvent)
            .where(CameraEvent.ts >= since)
            .where(CameraEvent.event_type == "offline")
        ).all()
        pgm_events = session.exec(
            select(CameraEvent)
            .where(CameraEvent.ts >= since)
            .where(col(CameraEvent.event_type).in_(["tally_pgm_on", "tally_pgm_off"]))
            .order_by(col(CameraEvent.ts).asc())
        ).all()

    # Total PGM seconds across all cameras in the period
    pgm_start: dict[str, float] = {}
    total_pgm = 0.0
    for r in pgm_events:
        if r.event_type == "tally_pgm_on":
            pgm_start[r.ip] = r.ts
        elif r.event_type == "tally_pgm_off" and r.ip in pgm_start:
            total_pgm += r.ts - pgm_start.pop(r.ip)
    for start in pgm_start.values():
        total_pgm += now - start

    return {
        "total_cameras": total_count,
        "online": online_count,
        "offline": offline_count,
        "online_pct": round(online_count / total_count * 100, 1) if total_count else 0,
        "mean_latency_ms": mean_latency,
        "incidents_in_period": len(incidents_today),
        "total_pgm_seconds": round(total_pgm),
        "total_pgm_human": _fmt_duration(total_pgm),
        "period": period,
    }


# ── Panasonic error status ────────────────────────────────────────────────────

@router.get("/errors")
def camera_errors():
    """
    Return the latest #RER error status for every Panasonic camera in the fleet.
    Polled in the background every 60s; only cameras that have been queried at
    least once will appear.  error_code "00" means no error since last power-on.
    """
    rows = []
    for loc, cams in state.location_map.items():
        for cam in cams:
            if cam.get("camera_type", "panasonic") != "panasonic":
                continue
            ip = cam["url"]
            cached = state.camera_error_cache.get(ip)
            rows.append({
                "ip": ip,
                "number": cam.get("number", ""),
                "name": cam.get("name", ""),
                "location": loc,
                "online": state.camera_status_cache.get(ip, {}).get("status") == "online",
                "error_code": cached["code"] if cached else None,
                "error_label": cached["label"] if cached else None,
                "is_error": cached is not None and cached["code"] != "00",
                "ts": cached["ts"] if cached else None,
            })
    rows.sort(key=lambda r: (not r["is_error"], r["location"], r["number"]))
    return rows


# ── Stats flush ──────────────────────────────────────────────────────────────

@router.delete("/events", dependencies=[Depends(require_admin)])
def flush_events():
    """Delete all CameraEvent rows, resetting uptime/incident history. Admin only."""
    with get_session() as session:
        session.exec(delete(CameraEvent))
        session.commit()
    return {"status": "cleared"}


# ── Usage CSV export ─────────────────────────────────────────────────────────

@router.get("/usage.csv")
def usage_csv(period: str = Query(default="7d")):
    """Download camera usage ranked by PGM tally time as CSV."""
    rows = most_used(period=period, limit=100)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Rank", "Camera Number", "IP", "Location", "PGM Time", "PGM Seconds", "PGM Count", "PVW Time", "PVW Seconds"])
    for i, r in enumerate(rows, 1):
        writer.writerow([
            i, r.get("number", ""), r.get("ip", ""), r.get("location", ""),
            r.get("pgm_time_human", ""), r.get("pgm_seconds", 0),
            r.get("pgm_count", 0),
            r.get("pvw_time_human", ""), r.get("pvw_seconds", 0),
        ])
    buf.seek(0)
    filename = f"ccd-usage-{period}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Helpers ───────────────────────────────────────────────────────────────────

def _fmt_duration(seconds: float) -> str:
    s = int(seconds)
    h, m = divmod(s, 3600)
    m, s = divmod(m, 60)
    if h:
        return f"{h}h {m}m"
    if m:
        return f"{m}m {s}s"
    return f"{s}s"
