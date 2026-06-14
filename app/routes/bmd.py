"""
Blackmagic Design camera control routes.

GET  /api/bmd/{ip}/state                      — all properties concurrently
GET  /api/bmd/{ip}/extended                   — lightweight: recording, drive, lens
POST /api/bmd/{ip}/record                     — {"recording": bool}

Lens:
  GET/PUT /api/bmd/{ip}/lens/focus            — {"normalised": 0-1}
  POST    /api/bmd/{ip}/lens/focus/auto       — trigger autofocus
  GET/PUT /api/bmd/{ip}/lens/iris             — {"normalised": 0-1}
  GET/PUT /api/bmd/{ip}/lens/zoom             — {"normalised": 0-1}

Video/Exposure:
  GET/PUT /api/bmd/{ip}/video/whiteBalance    — {"whiteBalance": int}  (Kelvin)
  POST    /api/bmd/{ip}/video/whiteBalance/auto
  GET/PUT /api/bmd/{ip}/video/whiteBalanceTint — {"whiteBalanceTint": int}
  GET/PUT /api/bmd/{ip}/video/gain            — {"gain": int}  (dB)
  GET/PUT /api/bmd/{ip}/video/iso             — {"iso": int}
  GET/PUT /api/bmd/{ip}/video/shutter         — {"shutterSpeed": int} or {"shutterAngle": int}
  GET/PUT /api/bmd/{ip}/video/ndFilter        — {"stop": int}
  GET/PUT /api/bmd/{ip}/video/autoExposure    — {"mode": str, "type": str}

Color Correction (all: {"luma", "red", "green", "blue"} except contrast/color):
  GET/PUT /api/bmd/{ip}/colorCorrection/lift
  GET/PUT /api/bmd/{ip}/colorCorrection/gamma
  GET/PUT /api/bmd/{ip}/colorCorrection/gain
  GET/PUT /api/bmd/{ip}/colorCorrection/offset
  GET/PUT /api/bmd/{ip}/colorCorrection/contrast   — {"pivot", "adjust"}
  GET/PUT /api/bmd/{ip}/colorCorrection/color      — {"hue", "saturation"}
  GET/PUT /api/bmd/{ip}/colorCorrection/lumaContribution — {"lumaContribution"}

Transport:
  GET/PUT /api/bmd/{ip}/transport/record      — same as /record
  POST    /api/bmd/{ip}/transport/play
  POST    /api/bmd/{ip}/transport/stop
  GET     /api/bmd/{ip}/transport/timecode

Presets:
  GET     /api/bmd/{ip}/presets
  GET/PUT /api/bmd/{ip}/presets/active        — {"preset": "filename.cset"}
"""

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from app.cameras import get_driver
from app.log import log_event

router = APIRouter(prefix="/api/bmd")


def _drv():
    try:
        return get_driver("blackmagic")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"BMD driver unavailable: {e}")


async def _get(ip: str, path: str):
    status, body = await _drv().api_get(ip, path)
    return JSONResponse(content=body, status_code=status if status < 500 else 502)


async def _put(ip: str, path: str, data: dict):
    status, body = await _drv().api_put(ip, path, data)
    return JSONResponse(content=body, status_code=status if status < 500 else 502)


# ── State ─────────────────────────────────────────────────────────────────────

@router.get("/{ip}/state")
async def bmd_state(ip: str):
    """All BMD properties fetched concurrently — single call for the control UI."""
    return await _drv().get_full_state(ip)


@router.get("/{ip}/extended")
async def bmd_extended(ip: str):
    """Lightweight summary: recording, drive remaining, lens (used by main dashboard)."""
    return await _drv().get_extended_info(ip)


# ── Recording ─────────────────────────────────────────────────────────────────

@router.post("/{ip}/record")
async def bmd_set_recording(ip: str, data: dict):
    recording = data.get("recording")
    if not isinstance(recording, bool):
        raise HTTPException(status_code=400, detail="'recording' must be a boolean")
    ok = await _drv().set_recording(ip, recording)
    if not ok:
        raise HTTPException(status_code=502, detail="Camera did not accept the record command")
    log_event("BMD_RECORD", f"{ip} recording {'started' if recording else 'stopped'}")
    return {"status": "ok", "recording": recording}


# ── Lens ──────────────────────────────────────────────────────────────────────

@router.get("/{ip}/lens/focus")
async def lens_focus_get(ip: str):
    return await _get(ip, "lens/focus")

@router.put("/{ip}/lens/focus")
async def lens_focus_put(ip: str, data: dict):
    return await _put(ip, "lens/focus", data)

@router.post("/{ip}/lens/focus/auto")
async def lens_focus_auto(ip: str):
    return await _put(ip, "lens/focus/doAutoFocus", {})

@router.get("/{ip}/lens/iris")
async def lens_iris_get(ip: str):
    return await _get(ip, "lens/iris")

@router.put("/{ip}/lens/iris")
async def lens_iris_put(ip: str, data: dict):
    return await _put(ip, "lens/iris", data)

@router.get("/{ip}/lens/zoom")
async def lens_zoom_get(ip: str):
    return await _get(ip, "lens/zoom")

@router.put("/{ip}/lens/zoom")
async def lens_zoom_put(ip: str, data: dict):
    return await _put(ip, "lens/zoom", data)


# ── Video / Exposure ──────────────────────────────────────────────────────────

@router.get("/{ip}/video/whiteBalance")
async def wb_get(ip: str):
    return await _get(ip, "video/whiteBalance")

@router.put("/{ip}/video/whiteBalance")
async def wb_put(ip: str, data: dict):
    return await _put(ip, "video/whiteBalance", data)

@router.post("/{ip}/video/whiteBalance/auto")
async def wb_auto(ip: str):
    return await _put(ip, "video/whiteBalance/doAuto", {})

@router.get("/{ip}/video/whiteBalanceTint")
async def wbt_get(ip: str):
    return await _get(ip, "video/whiteBalanceTint")

@router.put("/{ip}/video/whiteBalanceTint")
async def wbt_put(ip: str, data: dict):
    return await _put(ip, "video/whiteBalanceTint", data)

@router.get("/{ip}/video/gain")
async def gain_get(ip: str):
    return await _get(ip, "video/gain")

@router.put("/{ip}/video/gain")
async def gain_put(ip: str, data: dict):
    return await _put(ip, "video/gain", data)

@router.get("/{ip}/video/iso")
async def iso_get(ip: str):
    return await _get(ip, "video/iso")

@router.put("/{ip}/video/iso")
async def iso_put(ip: str, data: dict):
    return await _put(ip, "video/iso", data)

@router.get("/{ip}/video/shutter")
async def shutter_get(ip: str):
    return await _get(ip, "video/shutter")

@router.put("/{ip}/video/shutter")
async def shutter_put(ip: str, data: dict):
    return await _put(ip, "video/shutter", data)

@router.get("/{ip}/video/ndFilter")
async def nd_get(ip: str):
    return await _get(ip, "video/ndFilter")

@router.put("/{ip}/video/ndFilter")
async def nd_put(ip: str, data: dict):
    return await _put(ip, "video/ndFilter", data)

@router.get("/{ip}/video/autoExposure")
async def ae_get(ip: str):
    return await _get(ip, "video/autoExposure")

@router.put("/{ip}/video/autoExposure")
async def ae_put(ip: str, data: dict):
    return await _put(ip, "video/autoExposure", data)


# ── Color Correction ──────────────────────────────────────────────────────────

_CC_SECTIONS = {"lift", "gamma", "gain", "offset", "contrast", "color", "lumaContribution"}

@router.get("/{ip}/colorCorrection/{section}")
async def cc_get(ip: str, section: str):
    if section not in _CC_SECTIONS:
        raise HTTPException(status_code=400, detail=f"Unknown color section: {section}")
    return await _get(ip, f"colorCorrection/{section}")

@router.put("/{ip}/colorCorrection/{section}")
async def cc_put(ip: str, section: str, data: dict):
    if section not in _CC_SECTIONS:
        raise HTTPException(status_code=400, detail=f"Unknown color section: {section}")
    return await _put(ip, f"colorCorrection/{section}", data)


# ── Transport ─────────────────────────────────────────────────────────────────

@router.post("/{ip}/transport/play")
async def transport_play(ip: str):
    return await _put(ip, "transports/0/play", {})

@router.post("/{ip}/transport/stop")
async def transport_stop(ip: str):
    return await _put(ip, "transports/0/stop", {})

@router.get("/{ip}/transport/timecode")
async def transport_timecode(ip: str):
    return await _get(ip, "transports/0/timecode")


# ── Presets ───────────────────────────────────────────────────────────────────

@router.get("/{ip}/presets")
async def presets_list(ip: str):
    return await _get(ip, "presets")

@router.get("/{ip}/presets/active")
async def presets_active_get(ip: str):
    return await _get(ip, "presets/active")

@router.put("/{ip}/presets/active")
async def presets_active_put(ip: str, data: dict):
    return await _put(ip, "presets/active", data)
