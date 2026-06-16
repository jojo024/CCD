"""
Discovery routes — camera discovery management and app settings.

GET  /api/discovery/settings       — read all AppSetting rows
PUT  /api/discovery/settings       — upsert AppSetting rows
POST /api/discovery/scan           — run full discovery scan
GET  /api/discovery/pending        — list pending candidates
POST /api/discovery/approve        — approve candidate → inventory (+ optional DNS)
POST /api/discovery/dismiss        — dismiss candidate from pending queue
"""

from fastapi import APIRouter, HTTPException
from sqlmodel import select

from app.db import get_session
from app.db_models import AppSetting, Camera, CAM_TYPE_TO_DRIVER
from app.services import discovery as discovery_svc
from app.services.technitium import add_a_record, test_connection, sync_cameras_to_dns
from app.services.inventory import load_from_db
from app.log import log_event

router = APIRouter(prefix="/api/discovery")

_ALLOWED_SETTINGS = {
    "technitium_url",
    "technitium_token",
    "technitium_zone",
    "mdns_enabled",
    "mdns_service_type",
    "ip_ranges",
    "scan_interval",
}


def _load_settings() -> dict:
    with get_session() as session:
        rows = session.exec(select(AppSetting)).all()
        return {r.key: r.value for r in rows}


@router.get("/settings")
def get_settings():
    return _load_settings()


@router.put("/settings")
def update_settings(data: dict):
    with get_session() as session:
        for key, value in data.items():
            if key not in _ALLOWED_SETTINGS:
                continue
            row = session.get(AppSetting, key)
            if row:
                row.value = str(value)
            else:
                row = AppSetting(key=key, value=str(value))
            session.add(row)
        session.commit()
    return {"status": "saved"}


@router.post("/scan")
async def trigger_scan():
    settings = _load_settings()
    raw_ranges = settings.get("ip_ranges", "")
    settings["ip_ranges"] = [r.strip() for r in raw_ranges.split(",") if r.strip()]
    settings["mdns_enabled"] = settings.get("mdns_enabled", "true").lower() == "true"
    found = await discovery_svc.run_full_scan(settings)
    return {"found": len(found), "candidates": found}


@router.get("/pending")
async def list_pending():
    return await discovery_svc.get_pending()


@router.post("/approve")
async def approve_camera(data: dict):
    """
    Approve a pending candidate and add it to inventory.

    Required fields: ip
    Optional fields: name, location, number, camera_type, model_hint,
                     write_dns (bool), dns_name (str)
    """
    ip = (data.get("ip") or "").strip()
    if not ip:
        raise HTTPException(status_code=400, detail="ip required")

    pending = await discovery_svc.get_pending()
    candidate = next((p for p in pending if p["ip"] == ip), None)
    if not candidate:
        raise HTTPException(status_code=404, detail="IP not in pending queue")

    # Optional: write DNS A record via Technitium
    settings = _load_settings()
    if data.get("write_dns"):
        dns_name = (data.get("dns_name") or "").strip()
        if not dns_name:
            raise HTTPException(status_code=400, detail="dns_name required when write_dns is true")
        turl = settings.get("technitium_url", "")
        ttoken = settings.get("technitium_token", "")
        tzone = settings.get("technitium_zone", "")
        if not (turl and ttoken and tzone):
            raise HTTPException(status_code=422, detail="Technitium URL/token/zone not configured")
        ok = await add_a_record(turl, ttoken, tzone, dns_name, ip)
        if not ok:
            raise HTTPException(status_code=502, detail="DNS A-record write failed")

    camera_type = (data.get("camera_type") or "").strip() or candidate.get("camera_type", "panasonic")

    with get_session() as session:
        existing = session.exec(select(Camera).where(Camera.ip == ip)).first()
        if existing:
            raise HTTPException(status_code=409, detail=f"Camera {ip} already in inventory")
        cam = Camera(
            ip=ip,
            number=str(data.get("number", "") or ""),
            name=(data.get("name") or "").strip(),
            location=(data.get("location") or "").strip(),
            camera_type=camera_type,
            model_hint=(data.get("model_hint") or "").strip(),
            active=True,
        )
        session.add(cam)
        session.commit()

    load_from_db()
    await discovery_svc.dismiss_pending(ip)
    log_event("DISCOVERY_APPROVE", f"{ip} ({camera_type}) added to inventory")
    return {"status": "approved", "ip": ip}


@router.post("/dismiss")
async def dismiss_candidate(data: dict):
    ip = (data.get("ip") or "").strip()
    if not ip:
        raise HTTPException(status_code=400, detail="ip required")
    removed = await discovery_svc.dismiss_pending(ip)
    return {"status": "dismissed" if removed else "not_found"}


@router.post("/technitium/test")
async def technitium_test():
    settings = _load_settings()
    url   = settings.get("technitium_url", "")
    token = settings.get("technitium_token", "")
    if not (url and token):
        return {"ok": False, "error": "Technitium URL and API token not configured"}
    return await test_connection(url, token)


@router.post("/technitium/sync")
async def technitium_sync():
    settings = _load_settings()
    url   = settings.get("technitium_url", "")
    token = settings.get("technitium_token", "")
    zone  = settings.get("technitium_zone", "")
    if not (url and token and zone):
        return {"ok": False, "error": "Technitium URL, token, and zone must all be configured"}
    with get_session() as session:
        cameras = session.exec(select(Camera)).all()
    cam_list = [{"name": c.name, "ip": c.ip} for c in cameras]
    result = await sync_cameras_to_dns(url, token, zone, cam_list)
    log_event("TECHNITIUM_SYNC", f"synced={len(result['synced'])} skipped={len(result['skipped'])} failed={len(result['failed'])}")
    return result
