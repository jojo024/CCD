"""
Blackmagic Design extended routes.

GET  /api/bmd/{ip}/extended   — recording state, drive remaining, lens data
POST /api/bmd/{ip}/record     — body: {"recording": true|false}
"""

from fastapi import APIRouter, HTTPException

from app.cameras import get_driver
from app.log import log_event

router = APIRouter(prefix="/api/bmd")


def _bmd_driver():
    try:
        from app.cameras.blackmagic import BlackmagicDriver
        return get_driver("blackmagic")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"BMD driver unavailable: {e}")


@router.get("/{ip}/extended")
async def bmd_extended(ip: str):
    """Return transport, drive, and lens data for one BMD camera."""
    driver = _bmd_driver()
    return await driver.get_extended_info(ip)


@router.post("/{ip}/record")
async def bmd_set_recording(ip: str, data: dict):
    """
    Start or stop recording.
    Body: {"recording": true} or {"recording": false}
    """
    recording = data.get("recording")
    if not isinstance(recording, bool):
        raise HTTPException(status_code=400, detail="'recording' must be a boolean")

    driver = _bmd_driver()
    ok = await driver.set_recording(ip, recording)
    if not ok:
        raise HTTPException(status_code=502, detail="Camera did not accept the record command")

    action = "started" if recording else "stopped"
    log_event("BMD_RECORD", f"{ip} recording {action}")
    return {"status": "ok", "recording": recording}
