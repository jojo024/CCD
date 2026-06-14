"""
Health, metrics, and backup endpoints.

GET /health          — Docker/orchestrator health check (Item 7)
GET /metrics         — Prometheus text format (Item 10)
GET /api/system/backup — SQLite DB download (Item 13)
"""

import os
import time

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, PlainTextResponse, Response

from app.config import BASE_DIR
from app.routes.auth import require_auth
import app.state as state

router = APIRouter()

_DB_PATH = os.path.join(BASE_DIR, "ccd.db")


# ── Item 7: Health check ──────────────────────────────────────────────────────

@router.get("/health")
def health():
    total = sum(len(cams) for cams in state.location_map.values())
    online = sum(
        1 for d in state.camera_status_cache.values()
        if d.get("status") == "online"
    )
    return {"status": "ok", "cameras_total": total, "cameras_online": online}


# ── Item 10: Prometheus metrics ───────────────────────────────────────────────

@router.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics():
    total   = sum(len(cams) for cams in state.location_map.values())
    online  = sum(1 for d in state.camera_status_cache.values() if d.get("status") == "online")
    offline = total - online
    pgm_on  = sum(1 for t in state.tally_state.values() if t.get("pgm"))
    pvw_on  = sum(1 for t in state.tally_state.values() if t.get("pvw"))

    lines: list[str] = []

    def metric(name: str, help_text: str, mtype: str, value, labels: str = "") -> None:
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} {mtype}")
        label_str = f"{{{labels}}}" if labels else ""
        lines.append(f"{name}{label_str} {value}")

    metric("ccd_cameras_total",   "Total cameras in inventory",       "gauge",   total)
    metric("ccd_cameras_online",  "Cameras currently online",         "gauge",   online)
    metric("ccd_cameras_offline", "Cameras currently offline",        "gauge",   offline)
    metric("ccd_cameras_on_pgm",  "Cameras on program tally",         "gauge",   pgm_on)
    metric("ccd_cameras_on_pvw",  "Cameras on preview tally",         "gauge",   pvw_on)

    # Per-camera latency gauge
    lines.append("# HELP ccd_camera_latency_ms Camera ping latency in milliseconds")
    lines.append("# TYPE ccd_camera_latency_ms gauge")
    for loc, cams in state.location_map.items():
        for cam in cams:
            ip  = cam["url"]
            lat = state.camera_status_cache.get(ip, {}).get("latency")
            if lat is not None:
                num = cam.get("number", "").replace('"', "")
                lines.append(
                    f'ccd_camera_latency_ms{{ip="{ip}",number="{num}",location="{loc}"}} {lat}'
                )

    # Per-camera online status (1=online, 0=offline)
    lines.append("# HELP ccd_camera_online Camera online status (1=online 0=offline)")
    lines.append("# TYPE ccd_camera_online gauge")
    for loc, cams in state.location_map.items():
        for cam in cams:
            ip  = cam["url"]
            val = 1 if state.camera_status_cache.get(ip, {}).get("status") == "online" else 0
            num = cam.get("number", "").replace('"', "")
            lines.append(f'ccd_camera_online{{ip="{ip}",number="{num}",location="{loc}"}} {val}')

    lines.append(f"# scrape_time_ms {int(time.time() * 1000)}")
    return "\n".join(lines) + "\n"


# ── Item 13: Database backup ──────────────────────────────────────────────────

@router.get("/api/system/backup", dependencies=[Depends(require_auth)])
def backup_db():
    """Stream ccd.db as a file download."""
    if not os.path.exists(_DB_PATH):
        return Response(status_code=404, content="Database not found")
    return FileResponse(
        _DB_PATH,
        media_type="application/octet-stream",
        filename="ccd-backup.db",
        headers={"Content-Disposition": "attachment; filename=ccd-backup.db"},
    )
