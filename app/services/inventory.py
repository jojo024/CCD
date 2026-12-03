"""
Camera inventory — SQLite-backed, CSV-compatible.

Flow:
  startup         → init_db() creates tables if missing
                  → if DB is empty, import_csv_to_db() seeds from CSV
                  → load_from_db() populates location_map runtime cache

  CSV upload      → save raw CSV file, then import_csv_to_db(), then load_from_db()
  CSV edit (UI)   → write rows to DB directly, then load_from_db()
  CSV download    → export_db_to_csv() dumps DB rows back to CSV format
"""

import csv
import os
import asyncio
import time
from io import StringIO
from pathlib import Path

import aiofiles
import requests
from requests.auth import HTTPDigestAuth
from sqlalchemy import cast, Integer
from sqlmodel import Session, select

from app.config import CSV_FILE, BASE_DIR
from app.db import engine, get_session
from app.db_models import Camera, CAM_TYPE_TO_DRIVER
import app.state as state
from app.log import logger


# ----------------------------------------------------------------- CSV helpers

def _parse_csv_row(row: dict) -> Camera | None:
    """Convert a raw CSV row dict into a Camera DB model. Returns None if invalid.

    Supports both the current format (IP column) and the legacy format (URL column).
    """
    # New format uses "IP"; legacy format put the hostname in "URL"
    ip = (row.get("IP", "").strip() or row.get("URL", "").strip()).lower()
    number = row.get("CAM NUMBER", "").strip()
    location = row.get("LOCATION", "").strip()
    if not (ip and number and location):
        logger.debug(f"_parse_csv_row: skipping row with missing ip/number/location: {dict(row)!r}")
        return None

    model_hint = row.get("Cam Type", "").strip()
    camera_type = CAM_TYPE_TO_DRIVER.get(model_hint, "panasonic")

    # "Name" in current format; "NAME" in legacy format
    name = row.get("Name", row.get("NAME", number)).strip()

    return Camera(
        ip=ip,
        number=number,
        name=name,
        location=location,
        camera_type=camera_type,
        model_hint=model_hint,
        colour=row.get("Colour", "").strip(),
        active=row.get("Status", "").strip().lower() != "inactive",
        username=row.get("Username", "").strip(),
        password=row.get("Password", "").strip(),
    )


def import_csv_to_db() -> int:
    """
    Read CameraSetup.csv and upsert all rows into the DB.
    Returns the number of cameras imported.
    """
    imported = 0
    if not os.path.exists(CSV_FILE):
        logger.info(
            f"No {CSV_FILE} found; starting with an empty inventory. "
            "Add cameras in the editor (/edit), by CSV upload, or via Discovery."
        )
        return 0
    try:
        with open(CSV_FILE, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            with get_session() as session:
                for row in reader:
                    cam = _parse_csv_row(row)
                    if cam is None:
                        continue
                    existing = session.exec(select(Camera).where(Camera.ip == cam.ip)).first()
                    if existing:
                        # Update mutable fields; preserve cached model/title/version/fmt
                        existing.number = cam.number
                        existing.name = cam.name
                        existing.location = cam.location
                        existing.camera_type = cam.camera_type
                        existing.model_hint = cam.model_hint
                        existing.colour = cam.colour
                        existing.active = cam.active
                        # Only overwrite credentials when the CSV explicitly provides them
                        if cam.username:
                            existing.username = cam.username
                        if cam.password:
                            existing.password = cam.password
                        session.add(existing)
                    else:
                        session.add(cam)
                    imported += 1
                session.commit()
        logger.info(f"CSV import: {imported} cameras upserted into DB")
    except Exception as e:
        logger.exception(f"CSV import failed: {e}")
    return imported


def export_db_to_csv() -> str:
    """Dump all DB cameras to CSV using the current column format."""
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(["CAM NUMBER", "IP", "Cam Type", "LOCATION", "Colour", "Status", "Name", "Username", "Password"])
    with get_session() as session:
        cameras = session.exec(
            select(Camera).order_by(Camera.location, cast(Camera.number, Integer))
        ).all()
        for cam in cameras:
            writer.writerow([
                cam.number, cam.ip, cam.model_hint, cam.location,
                cam.colour, "" if cam.active else "inactive",
                cam.name, cam.username, cam.password,
            ])
    logger.info(f"CSV export: {len(cameras)} cameras")
    return buf.getvalue()


def load_from_db() -> None:
    """
    Rebuild location_map from the DB.
    Each entry includes camera_type so services can look up the correct driver.
    """
    new_map: dict = {}
    try:
        with get_session() as session:
            cameras = session.exec(
                select(Camera).where(Camera.active == True)
                .order_by(Camera.location, cast(Camera.number, Integer))
            ).all()
            for cam in cameras:
                new_map.setdefault(cam.location, []).append({
                    "number": cam.number,
                    "name": cam.name,
                    "url": cam.ip,
                    "camera_type": cam.camera_type,
                    "colour": cam.colour,
                    "maintenance": cam.maintenance,
                    "auth_token": cam.auth_token,
                    "username": cam.username,
                    "password": cam.password,
                    # Preserved cached fields (empty until status service fills them)
                    "model": cam.model,
                    "title": cam.title,
                    "version": cam.version,
                    "format": cam.fmt,
                })
        state.location_map = new_map
        total = sum(len(v) for v in new_map.values())
        logger.info(f"location_map loaded: {total} cameras across {len(new_map)} locations")

        # Mark cameras with no confirmed type as eligible for auto-detection.
        # Condition: model_hint is empty AND camera_type is still the default "panasonic"
        # (meaning the user never explicitly set a type — e.g. added via Discovery).
        state.pending_type_detection = {
            cam.ip
            for cam in cameras
            if not cam.model_hint and cam.camera_type == "panasonic"
        }
        if state.pending_type_detection:
            logger.info(
                f"load_from_db: {len(state.pending_type_detection)} camera(s) queued for auto-detection: "
                f"{sorted(state.pending_type_detection)}"
            )
    except Exception as e:
        logger.exception(f"load_from_db failed: {e}")


def load_csv() -> None:
    """
    Legacy entry point: import CSV then load into location_map.
    Preserved for backward compat with upload_csv route.
    """
    import_csv_to_db()
    load_from_db()


async def save_csv_rows(rows: list) -> None:
    """Write a list-of-lists (from the CSV editor UI) back to the CSV file, then re-import."""
    buf = StringIO()
    csv.writer(buf).writerows(rows)
    async with aiofiles.open(CSV_FILE, mode="w", encoding="utf-8") as f:
        await f.write(buf.getvalue())
    logger.info(f"save_csv_rows: wrote {len(rows)} rows to {CSV_FILE}")
    import_csv_to_db()
    load_from_db()


# ----------------------------------------------------------- scene file helpers

def _fetch_with_retries(url: str, username: str, password: str, retries: int = 3, delay: int = 1):
    headers = {"Referer": f"http://{url.split('/')[2]}/admin/index.html"}
    auth = HTTPDigestAuth(username, password)
    session = requests.Session()
    for attempt in range(1, retries + 1):
        try:
            prepared = session.prepare_request(requests.Request("GET", url, headers=headers, auth=auth))
            response = session.send(prepared, timeout=10)
            if response.status_code == 200:
                return response
        except Exception as e:
            logger.warning(f"Fetch attempt {attempt} failed for {url}: {e}")
        time.sleep(delay)
    raise Exception(f"Failed to fetch {url} after {retries} attempts.")


def download_all_scenes(ip: str, username: str, password: str) -> None:
    scene_dir = Path(BASE_DIR) / "scenefiles"
    scene_dir.mkdir(exist_ok=True)
    model = "UnknownModel"
    for scene_num in range(1, 5):
        url = f"http://{ip}/cgi-bin/datadown?type={scene_num}"
        try:
            response = _fetch_with_retries(url, username, password)
            content = response.content.decode(errors="ignore")
            lines = content.strip().splitlines()
            if model == "UnknownModel" and lines:
                first_line = lines[0].strip()
                model = first_line.split()[0] if first_line else "UnknownModel"
            filename = f"{model}_CSettingScene{scene_num}.cs{scene_num}"
            (scene_dir / filename).write_text("\n".join(lines))
            logger.info(f"Scene saved: {filename}")
        except Exception as e:
            logger.error(f"Scene {scene_num} download failed for {ip}: {e}")


def upload_scene_to_camera(ip: str, username: str, password: str, scene_path: str):
    if not Path(scene_path).exists():
        raise FileNotFoundError(scene_path)
    with open(scene_path, "rb") as f:
        r = requests.post(
            f"http://{ip}/cgi-bin/dataup",
            files={"backupdata": (Path(scene_path).name, f, "application/octet-stream")},
            auth=HTTPDigestAuth(username, password),
            timeout=15,
        )
    return r
