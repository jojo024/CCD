import asyncio
import os
from datetime import datetime

import requests
from requests.auth import HTTPDigestAuth
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

import app.state as state
from app.config import LOG_FILE, STATIC_DIR, format_hex_map, freq_domain_map
from app.log import log_event, log_error
from app.services.status import update_models, async_camera_status

router = APIRouter()


@router.get("/camera_settings")
async def serve_camera_settings():
    return FileResponse(os.path.join(STATIC_DIR, "settings.html"))


@router.post("/sync_time")
async def sync_time(data: dict):
    username = data.get("username")
    password = data.get("password")

    if not username or not password:
        raise HTTPException(status_code=400, detail="Missing username or password")

    await async_camera_status()

    now = datetime.now().astimezone()
    offset_minutes = int(now.utcoffset().total_seconds() // 60)
    timezone_code = (offset_minutes // 30) + 24

    base_payload = {
        "date_hour": now.hour, "date_min": now.minute, "date_sec": now.second,
        "date_year": now.year, "date_month": now.month, "date_day": now.day,
        "timezone": timezone_code,
    }

    failures, synced = [], []

    for cams in state.location_map.values():
        for cam in cams:
            ip = cam["url"]
            if state.camera_status_cache.get(ip, {}).get("status") != "online":
                continue

            model = cam.get("model", "generic").lower()

            if "AW-UE150" in model or "AW-UE70" in model:
                url = f"http://{ip}/cgi-bin/date_time"
                payload = base_payload
            elif "AW-HE130" in model or "AW-HR140" in model:
                url = f"http://{ip}/cgi-bin/set_basic"
                payload = {
                    "set_hour": now.hour, "set_minute": now.minute, "set_second": now.second,
                    "set_year": now.year, "set_month": now.month, "set_day": now.day,
                    "timezone": timezone_code, "set_time": 1,
                }
            elif "FR7" in model:
                weekday = (now.weekday() + 1) % 7 + 1
                time_str = now.strftime(f"%y%m%d%H%M%S{weekday}")
                url = f"http://{ip}/command/datetime.cgi"
                payload = {"Time": time_str, "TimeZone": timezone_code}
            else:
                url = f"http://{ip}/cgi-bin/date_time"
                payload = base_payload

            try:
                r = requests.post(url, data=payload, auth=HTTPDigestAuth(username, password), timeout=3)
                if r.status_code != 200:
                    log_error("TIME_SYNC_FAIL", f"{ip} status {r.status_code}")
                    failures.append(ip)
                else:
                    log_event("TIME_SYNC", f"{ip} synced to {now.isoformat()} TZ={timezone_code}")
                    synced.append(ip)
            except Exception as e:
                log_error("TIME_SYNC_ERROR", f"{ip} error {e}")
                failures.append(ip)

    result: dict = {"status": "success" if not failures else "partial", "synced": synced}
    if failures:
        result["failed"] = failures
        return JSONResponse(content=result, status_code=207)
    return result


@router.post("/update_camera_frequency")
async def update_camera_frequency(data: dict):
    format_name = data.get("format")
    username = data.get("username")
    password = data.get("password")

    hex_val = format_hex_map.get(format_name)
    if not hex_val:
        raise HTTPException(status_code=400, detail="Invalid format name")

    target_domain = freq_domain_map.get(hex_val.upper(), "")
    rebooting = []

    for cams in state.location_map.values():
        for cam in cams:
            ip = cam["url"]
            if state.camera_status_cache.get(ip, {}).get("status") != "online":
                continue
            current_format = cam.get("format", "").replace("0x", "").upper().zfill(2)
            current_domain = freq_domain_map.get(current_format, "")
            if current_domain != target_domain:
                try:
                    url = f"http://{ip}/cgi-bin/aw_cam?cmd=OSE:77:{target_domain}&res=1"
                    r = requests.get(url, auth=HTTPDigestAuth(username, password), timeout=5)
                    if r.status_code == 200:
                        rebooting.append(ip)
                        log_event("FREQ_SWITCH", f"{ip} -> domain {target_domain}")
                except Exception as e:
                    log_error("FREQ_SWITCH_FAIL", f"{ip} -> {e}")

    return {"rebooting": rebooting}


@router.post("/apply_camera_format")
async def apply_camera_format(data: dict):
    format_name = data.get("format")
    username = data.get("username")
    password = data.get("password")

    if not format_name or format_name not in format_hex_map:
        raise HTTPException(status_code=400, detail="Invalid format")

    hex_value = format_hex_map[format_name].upper()
    required_domain = freq_domain_map.get(hex_value)
    updated, already_correct, failed = [], [], []
    seen_ips: set = set()

    for cams in state.location_map.values():
        for cam in cams:
            ip = cam["url"]
            number = cam.get("number")
            if ip in seen_ips:
                continue
            seen_ips.add(ip)

            if state.camera_status_cache.get(ip, {}).get("status") != "online":
                continue

            try:
                r = requests.get(
                    f"http://{ip}/cgi-bin/aw_cam?cmd=QSA:87&res=1",
                    auth=HTTPDigestAuth(username, password), timeout=5,
                )
                if r.status_code != 200:
                    failed.append(f"{number} ({ip}) - format query failed")
                    continue

                current_hex = ""
                for line in r.text.strip().splitlines():
                    if "OSA:87:" in line:
                        current_hex = line.split("OSA:87:")[-1].strip().upper().zfill(2)
                        break

                current_domain = freq_domain_map.get(current_hex)
                if current_domain != required_domain:
                    r = requests.get(
                        f"http://{ip}/cgi-bin/aw_cam?cmd=OSE:77:{required_domain}&res=1",
                        auth=HTTPDigestAuth(username, password), timeout=10,
                    )
                    if r.status_code != 200:
                        failed.append(f"{number} ({ip}) - freq switch failed")
                        continue
                    await asyncio.sleep(20)

                if current_hex != hex_value:
                    r = requests.get(
                        f"http://{ip}/cgi-bin/aw_cam?cmd=OSA:87:{hex_value}&res=1",
                        auth=HTTPDigestAuth(username, password), timeout=10,
                    )
                    if r.status_code != 200:
                        failed.append(f"{number} ({ip}) - format set failed")
                        continue
                    await asyncio.sleep(1)

                r = requests.get(
                    f"http://{ip}/cgi-bin/aw_cam?cmd=QSA:87&res=1",
                    auth=HTTPDigestAuth(username, password), timeout=5,
                )
                if r.status_code != 200:
                    failed.append(f"{number} ({ip}) - recheck failed")
                    continue

                new_hex = ""
                for line in r.text.strip().splitlines():
                    if "OSA:87:" in line:
                        new_hex = line.split("OSA:87:")[-1].strip().upper().zfill(2)
                        break

                if new_hex == hex_value:
                    updated.append(f"{number} ({ip})")
                    cam["format"] = hex_value
                elif new_hex == current_hex:
                    already_correct.append(f"{number} ({ip})")
                else:
                    failed.append(f"{number} ({ip}) - still {new_hex}, expected {hex_value}")

            except Exception as e:
                failed.append(f"{number} ({ip}) - exception: {e}")

    state.camera_info_cache.clear()
    await update_models()
    await async_camera_status()
    return {"updated": updated, "already_correct": already_correct, "failed": failed}


@router.get("/view_log", response_class=HTMLResponse)
def view_log():
    try:
        with open(LOG_FILE, "r") as f:
            content = f.read()
        return f"<pre style='white-space:pre-wrap;word-wrap:break-word;padding:1em;background:#111;color:#eee'>{content}</pre>"
    except FileNotFoundError:
        return "<p>Log file not found.</p>"


@router.get("/download_log")
async def download_log():
    return FileResponse(LOG_FILE, media_type="text/plain", filename="system.log")


@router.post("/clear_log")
async def clear_log():
    open(LOG_FILE, "w").close()
    log_event("CLEAR_LOG", "Log cleared")
    return {"status": "Log cleared"}
