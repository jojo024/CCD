import os
import io
import csv as csv_lib
from fastapi import APIRouter, HTTPException, UploadFile, File
from fastapi.responses import FileResponse, Response, JSONResponse
from pydantic import BaseModel
from sqlalchemy import cast, Integer
from sqlmodel import select

from app.config import STATIC_DIR
from app.db import get_session
from app.db_models import Camera, CAM_TYPE_TO_DRIVER
from app.services.inventory import import_csv_to_db, load_from_db, export_db_to_csv
from app.services.status import update_models

router = APIRouter()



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


@router.post("/api/cameras", status_code=201)
def create_camera(payload: CameraPayload):
    with get_session() as session:
        existing = session.exec(select(Camera).where(Camera.ip == payload.ip)).first()
        if existing:
            raise HTTPException(status_code=409, detail=f"Camera with IP {payload.ip!r} already exists")
        cam = Camera(**payload.model_dump())
        session.add(cam)
        session.commit()
        session.refresh(cam)
        load_from_db()
        return {"id": cam.id, "status": "created"}


@router.put("/api/cameras/{camera_id}")
def update_camera(camera_id: int, payload: CameraPayload):
    with get_session() as session:
        cam = session.get(Camera, camera_id)
        if not cam:
            raise HTTPException(status_code=404, detail="Camera not found")
        for field, value in payload.model_dump().items():
            setattr(cam, field, value)
        session.add(cam)
        session.commit()
        load_from_db()
        return {"status": "updated"}


@router.delete("/api/cameras/{camera_id}")
def delete_camera(camera_id: int):
    with get_session() as session:
        cam = session.get(Camera, camera_id)
        if not cam:
            raise HTTPException(status_code=404, detail="Camera not found")
        session.delete(cam)
        session.commit()
        load_from_db()
        return {"status": "deleted"}


@router.post("/api/cameras/renumber")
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
    return {"status": "renumbered", "total": len(cameras)}


# ────────────────────────────────────────────────────────────────────────────
# CSV import / export  (convenience only — DB is the source of truth)
# ────────────────────────────────────────────────────────────────────────────

@router.post("/upload_csv")
async def upload_csv(file: UploadFile = File(...)):
    """Parse a CSV in memory and upsert into the DB. Does not write to disk."""
    if not (file.filename or "").endswith(".csv"):
        raise HTTPException(status_code=400, detail="File must be a .csv")
    try:
        content = (await file.read()).decode("utf-8-sig")
        reader = csv_lib.DictReader(io.StringIO(content))
        imported = 0
        with get_session() as session:
            for row in reader:
                ip = row.get("URL", "").strip()
                number = row.get("CAM NUMBER", "").strip()
                location = row.get("LOCATION", "").strip()
                if not (ip and number and location):
                    continue
                model_hint = row.get("Cam Type", "").strip()
                cam_data = {
                    "ip": ip, "number": number,
                    "name": row.get("NAME", number).strip(),
                    "location": location,
                    "camera_type": CAM_TYPE_TO_DRIVER.get(model_hint, "panasonic"),
                    "model_hint": model_hint,
                    "colour": row.get("Colour", "").strip(),
                    "active": row.get("Status", "").strip().lower() != "inactive",
                }
                existing = session.exec(select(Camera).where(Camera.ip == ip)).first()
                if existing:
                    for k, v in cam_data.items():
                        setattr(existing, k, v)
                    session.add(existing)
                else:
                    session.add(Camera(**cam_data))
                imported += 1
            session.commit()
        load_from_db()
        await update_models()
        return {"status": "imported", "cameras": imported}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/get_csv")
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

@router.get("/edit_csv")
async def serve_edit_csv():
    return FileResponse(os.path.join(STATIC_DIR, "edit.html"))
