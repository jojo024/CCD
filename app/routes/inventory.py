"""
Camera inventory routes.

Handles all CRUD operations for the Camera DB table and CSV import/export.
DB is the source of truth; every mutation ends with load_from_db() so the
in-memory location_map stays in sync.

Endpoints:
  GET    /api/cameras                   — list all cameras
  POST   /api/cameras                   — create single camera
  PUT    /api/cameras/{id}              — update single camera
  DELETE /api/cameras/{id}              — delete single camera
  DELETE /api/cameras                   — delete all cameras
  POST   /api/cameras/{id}/detect       — auto-detect camera type
  POST   /api/cameras/renumber          — assign sequential numbers
  POST   /upload_csv                    — import CSV (upsert or replace)
  GET    /get_csv                       — export DB as CSV download
  GET    /edit_csv                      — serve inventory editor UI
"""

import os
import io
import csv as csv_lib
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import FileResponse, Response, JSONResponse
from pydantic import BaseModel, field_validator
from sqlalchemy import cast, Integer
from sqlmodel import select

from app.config import STATIC_DIR
from app.db import get_session
from app.db_models import Camera, CAM_TYPE_TO_DRIVER
from app.log import log_event, logger
import app.state as _state
from app.routes.auth import require_admin, require_page
from app.services.inventory import import_csv_to_db, load_from_db, export_db_to_csv
from app.services.status import update_models

router = APIRouter()
_edit_csv = [Depends(require_page("edit_csv"))]


def _invalidate_camera(ip: str, camera_type: str, model_hint: str) -> None:
    """
    Clear the 1-hour info cache for ip so the next poll re-fetches model/version
    with the current credentials.  Also re-queues auto-detection when a camera's
    type is still unconfirmed — e.g. user just added credentials to a newly
    discovered camera that hasn't been identified yet.
    """
    _state.camera_info_cache.pop(ip, None)
    if not model_hint and camera_type == "panasonic":
        _state.pending_type_detection.add(ip)



# ────────────────────────────────────────────────────────────────────────────
# Camera CRUD  (DB-direct — no CSV involved)
# ────────────────────────────────────────────────────────────────────────────

class CameraPayload(BaseModel):
    ip: str
    number: str = ""
    name: str = ""
    location: str
    camera_type: str = "panasonic"
    model_hint: str = ""
    colour: str = ""
    active: bool = True
    maintenance: bool = False
    auth_token: str = ""   # BMD Bearer token — set on camera web UI under Device Access
    username: str = ""     # HTTP Digest username (Sony FR7, Panasonic admin ops)
    password: str = ""     # HTTP Digest password
    lrc_destination_id: int | None = None
    lrc_source_id: int | None = None

    @field_validator("ip", mode="before")
    @classmethod
    def _normalise_ip(cls, v: object) -> object:
        return v.lower() if isinstance(v, str) else v


@router.get("/api/cameras")
def list_cameras():
    with get_session() as session:
        cameras = session.exec(
            select(Camera).order_by(Camera.location, cast(Camera.number, Integer))
        ).all()
        return [
            {
                "id": c.id, "ip": c.ip, "number": c.number, "name": c.name,
                "location": c.location, "camera_type": c.camera_type,
                "model_hint": c.model_hint, "colour": c.colour, "active": c.active,
                "auth_token": c.auth_token, "username": c.username, "password": c.password,
                "lrc_destination_id": c.lrc_destination_id,
                "lrc_source_id": c.lrc_source_id,
                "model": c.model, "title": c.title, "version": c.version, "fmt": c.fmt,
            }
            for c in cameras
        ]


@router.post("/api/cameras", status_code=201, dependencies=_edit_csv)
def create_camera(payload: CameraPayload):
    with get_session() as session:
        existing = session.exec(select(Camera).where(Camera.ip == payload.ip)).first()
        if existing:
            raise HTTPException(status_code=409, detail=f"Camera with IP {payload.ip!r} already exists")
        cam = Camera(**payload.model_dump())
        session.add(cam)
        session.commit()
        session.refresh(cam)
        ip, camera_type, model_hint = cam.ip, cam.camera_type, cam.model_hint
        cam_id, number, location = cam.id, cam.number, cam.location
    load_from_db()
    _invalidate_camera(ip, camera_type, model_hint)
    log_event("INVENTORY", f"Camera created: #{number} {ip} ({location})")
    return {"id": cam_id, "status": "created"}


@router.put("/api/cameras/{camera_id}", dependencies=_edit_csv)
def update_camera(camera_id: int, payload: CameraPayload):
    with get_session() as session:
        cam = session.get(Camera, camera_id)
        if not cam:
            raise HTTPException(status_code=404, detail="Camera not found")
        old_ip = cam.ip
        for field, value in payload.model_dump().items():
            setattr(cam, field, value)
        session.add(cam)
        session.commit()
        ip, camera_type, model_hint = cam.ip, cam.camera_type, cam.model_hint
        location = cam.location
    load_from_db()
    _invalidate_camera(ip, camera_type, model_hint)
    if old_ip != ip:
        _state.camera_info_cache.pop(old_ip, None)
    log_event("INVENTORY", f"Camera updated: id={camera_id} ip={old_ip} → {ip} ({location})")
    return {"status": "updated"}


@router.delete("/api/cameras", dependencies=_edit_csv)
def delete_all_cameras():
    with get_session() as session:
        cameras = session.exec(select(Camera)).all()
        for cam in cameras:
            session.delete(cam)
        session.commit()
        deleted = len(cameras)
    load_from_db()
    log_event("INVENTORY", f"All cameras deleted ({deleted} rows removed)")
    return {"status": "deleted", "total": deleted}


@router.delete("/api/cameras/{camera_id}", dependencies=_edit_csv)
def delete_camera(camera_id: int):
    with get_session() as session:
        cam = session.get(Camera, camera_id)
        if not cam:
            raise HTTPException(status_code=404, detail="Camera not found")
        ip, number, location = cam.ip, cam.number, cam.location
        session.delete(cam)
        session.commit()
    load_from_db()
    _state.camera_info_cache.pop(ip, None)
    _state.pending_type_detection.discard(ip)
    log_event("INVENTORY", f"Camera deleted: #{number} {ip} ({location})")
    return {"status": "deleted"}


@router.post("/api/cameras/{camera_id}/detect", dependencies=_edit_csv)
async def detect_camera(camera_id: int):
    """Probe the camera at its IP and auto-detect its type. Updates DB and location_map."""
    with get_session() as session:
        cam = session.get(Camera, camera_id)
        if not cam:
            raise HTTPException(status_code=404, detail="Camera not found")
        ip = cam.ip

    from app.services.detection import detect_camera_type
    camera_type, model_hint = await detect_camera_type(ip)

    with get_session() as session:
        cam = session.get(Camera, camera_id)
        if cam:
            cam.camera_type = camera_type
            cam.model_hint = model_hint
            session.add(cam)
            session.commit()

    load_from_db()
    log_event("INVENTORY", f"Manual detect: {ip} → camera_type={camera_type!r} model_hint={model_hint!r}")
    return {"status": "detected", "ip": ip, "camera_type": camera_type, "model_hint": model_hint}


@router.post("/api/cameras/renumber", dependencies=_edit_csv)
def renumber_cameras():
    """Assign sequential numbers 1, 2, 3… to all cameras ordered by location then current number."""
    with get_session() as session:
        cameras = session.exec(
            select(Camera).order_by(Camera.location, cast(Camera.number, Integer))
        ).all()
        for i, cam in enumerate(cameras, start=1):
            cam.number = str(i)
            session.add(cam)
        session.commit()
    load_from_db()
    log_event("INVENTORY", f"Cameras renumbered: {len(cameras)} cameras assigned sequential numbers")
    return {"status": "renumbered", "total": len(cameras)}


# ────────────────────────────────────────────────────────────────────────────
# CSV import / export  (convenience only — DB is the source of truth)
# ────────────────────────────────────────────────────────────────────────────

@router.post("/upload_csv", dependencies=_edit_csv)
async def upload_csv(file: UploadFile = File(...), replace: bool = False):
    """Parse a CSV in memory and upsert (or replace) cameras in the DB.

    replace=true: delete all existing cameras first, then insert from CSV.
    replace=false (default): upsert by IP — update existing rows, insert new ones.
    Credentials (username/password) are preserved for existing cameras when the
    CSV leaves those columns blank.
    """
    if not (file.filename or "").endswith(".csv"):
        raise HTTPException(status_code=400, detail="File must be a .csv")
    try:
        content = (await file.read()).decode("utf-8-sig")
        reader = csv_lib.DictReader(io.StringIO(content))
        imported = 0
        with get_session() as session:
            if replace:
                all_cams = session.exec(select(Camera)).all()
                for c in all_cams:
                    session.delete(c)
                session.flush()
            for row in reader:
                # Support new format (IP column) and legacy format (URL column)
                ip = (row.get("IP", "").strip() or row.get("URL", "").strip()).lower()
                number = row.get("CAM NUMBER", "").strip()
                location = row.get("LOCATION", "").strip()
                if not (ip and number and location):
                    continue
                model_hint = row.get("Cam Type", "").strip()
                # "Name" in current format; "NAME" in legacy format
                name = row.get("Name", row.get("NAME", number)).strip()
                username = row.get("Username", "").strip()
                password = row.get("Password", "").strip()
                cam_data = {
                    "ip": ip, "number": number, "name": name,
                    "location": location,
                    "camera_type": CAM_TYPE_TO_DRIVER.get(model_hint, "panasonic"),
                    "model_hint": model_hint,
                    "colour": row.get("Colour", "").strip(),
                    "active": row.get("Status", "").strip().lower() != "inactive",
                }
                existing = session.exec(select(Camera).where(Camera.ip == ip)).first()
                if existing and not replace:
                    for k, v in cam_data.items():
                        setattr(existing, k, v)
                    # Only overwrite credentials when the CSV explicitly provides them
                    if username:
                        existing.username = username
                    if password:
                        existing.password = password
                    session.add(existing)
                else:
                    cam_data["username"] = username
                    cam_data["password"] = password
                    session.add(Camera(**cam_data))
                imported += 1
            session.commit()
        load_from_db()
        # Clear all cached info — credentials may have changed for many cameras
        _state.camera_info_cache.clear()
        await update_models()
        mode = "replace" if replace else "upsert"
        log_event("INVENTORY", f"CSV import ({mode}): {imported} cameras imported from {file.filename!r}")
        return {"status": "imported", "cameras": imported}
    except Exception as e:
        logger.exception(f"CSV import failed for {file.filename!r}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/get_csv", dependencies=_edit_csv)
def get_csv():
    """Export the current DB inventory as a downloadable CSV."""
    return Response(
        content=export_db_to_csv(),
        media_type="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=CameraSetup.csv",
            "Cache-Control": "no-store",
        },
    )


# ────────────────────────────────────────────────────────────────────────────
# Editor UI
# ────────────────────────────────────────────────────────────────────────────

@router.get("/edit_csv", dependencies=_edit_csv)
async def serve_edit_csv():
    return FileResponse(os.path.join(STATIC_DIR, "edit.html"))
