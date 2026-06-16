"""
Blackmagic Design Studio Camera driver.

Protocol:  REST API over HTTP  (documented in documentation/RESTAPIforBlackmagicCameras.pdf)
Base URL:  http://{ip}/control/api/v1/
Auth:      Bearer token (configured on camera web UI, stored per-camera in DB or BMD_API_TOKEN env)

Firmware requirement: 8.6+ for Pocket Cinema; Studio Camera Micro supported from launch firmware.

Key endpoints:
  GET  /system                       — codecFormat, videoFormat
  GET  /system/product               — softwareVersion, productName, deviceName
  GET  /video                        — videoFormat details
  GET  /lens                         — iris, zoom, focus (all at once)
  GET  /lens/iris                    — {normalised, apertureStop}
  PUT  /lens/iris                    — {normalised}
  GET  /lens/zoom                    — {normalised, focalLength}
  PUT  /lens/zoom                    — {normalised}
  GET  /lens/focus                   — {normalised}
  PUT  /lens/focus                   — {normalised}
  PUT  /lens/focus/doAutoFocus       — trigger autofocus
  GET  /video/whiteBalance           — {whiteBalance}
  PUT  /video/whiteBalance           — {whiteBalance}  (Kelvin)
  PUT  /video/whiteBalance/doAuto    — trigger auto white balance
  GET  /video/whiteBalanceTint       — {whiteBalanceTint}
  PUT  /video/whiteBalanceTint       — {whiteBalanceTint}
  GET  /video/gain                   — {gain}  (dB)
  PUT  /video/gain                   — {gain}
  GET  /video/iso                    — {iso}
  PUT  /video/iso                    — {iso}
  GET  /video/shutter                — {shutterSpeed} or {shutterAngle}
  PUT  /video/shutter                — {shutterSpeed} or {shutterAngle}
  GET  /video/ndFilter               — {stop}
  PUT  /video/ndFilter               — {stop}
  GET  /video/autoExposure           — {mode, type}
  PUT  /video/autoExposure           — {mode, type}
  GET  /colorCorrection/lift         — {luma, red, green, blue}
  PUT  /colorCorrection/lift         — same
  GET/PUT /colorCorrection/gamma     — same
  GET/PUT /colorCorrection/gain      — same
  GET/PUT /colorCorrection/offset    — same
  GET/PUT /colorCorrection/contrast  — {pivot, adjust}
  GET/PUT /colorCorrection/color     — {hue, saturation}
  GET/PUT /colorCorrection/lumaContribution — {lumaContribution}
  GET  /transports/0/record          — {recording}
  PUT  /transports/0/record          — {recording}
  PUT  /transports/0/play            — start playback
  PUT  /transports/0/stop            — stop playback
  GET  /transports/0/timecode        — {timecode} (BCD integer)
  GET  /presets                      — {presets: [filename, ...]}
  GET  /presets/active               — {preset: filename}
  PUT  /presets/active               — {preset: filename}
  GET  /media/workingset             — {workingset: [{index, deviceName, status, totalSpace, remainingSpace, recordingTimeAvailable}, null, ...]}
                                       null entries = empty/unformatted slots; recordingTimeAvailable in seconds at current format
  GET  /system/format                — {codec, recordResolution, frameRate}
"""

import asyncio
import json
import os
import time

import aiohttp

from app.cameras.base import CameraDriver, CameraInfo
from app.log import logger

_DEFAULT_TOKEN = os.getenv("BMD_API_TOKEN", "")

_BASE = "/control/api/v1"


class BlackmagicDriver(CameraDriver):

    # ------------------------------------------------------------------ ping

    async def ping(self, ip: str) -> tuple[bool, int | None]:
        try:
            start = time.perf_counter()
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"http://{ip}{_BASE}/system",
                    headers=self._auth_headers(ip),
                    timeout=aiohttp.ClientTimeout(total=1),
                ) as r:
                    latency = int((time.perf_counter() - start) * 1000)
                    # Any HTTP response (including 401 when no token is configured)
                    # means the camera's web server is up — treat as online.
                    return r.status < 500, latency
        except Exception:
            return False, None

    # ------------------------------------------------------- send_command

    async def send_command(self, ip: str, command: str) -> dict:
        """
        Generic proxy. command is JSON:
          {"method": "GET|PUT", "path": "/control/api/v1/...", "body": {...}}
        """
        try:
            cmd = json.loads(command)
        except Exception:
            return {"error": f"Invalid BMD command format: {command!r}"}

        method = cmd.get("method", "GET").upper()
        path = cmd.get("path", "")
        body = cmd.get("body")
        url = f"http://{ip}{path}"
        headers = self._auth_headers(ip)

        try:
            async with aiohttp.ClientSession() as session:
                if method == "PUT":
                    async with session.put(
                        url, json=body, headers=headers,
                        timeout=aiohttp.ClientTimeout(total=3),
                    ) as r:
                        text = await r.text()
                        return {"status": "success", "response": text}
                else:
                    async with session.get(
                        url, headers=headers,
                        timeout=aiohttp.ClientTimeout(total=3),
                    ) as r:
                        text = await r.text()
                        return {"status": "success", "response": text}
        except asyncio.TimeoutError:
            return {"error": "timeout"}
        except Exception as e:
            return {"error": "request failed", "details": str(e)}

    # ------------------------------------------------------------ get_info

    async def get_info(self, ip: str) -> CameraInfo:
        model, title, version, fmt = "Blackmagic Studio Camera", "", "", ""
        try:
            async with aiohttp.ClientSession() as session:
                # /system/product returns softwareVersion, productName, deviceName
                try:
                    async with session.get(
                        f"http://{ip}{_BASE}/system/product",
                        headers=self._auth_headers(ip),
                        timeout=aiohttp.ClientTimeout(total=2),
                    ) as r:
                        if r.status == 200:
                            data = await r.json(content_type=None)
                            version = data.get("softwareVersion", "")
                            if data.get("productName"):
                                model = data["productName"]
                            title = data.get("deviceName", "")
                except Exception:
                    pass
                # /system/format returns {codec, recordResolution, frameRate} for the fmt field
                try:
                    async with session.get(
                        f"http://{ip}{_BASE}/system/format",
                        headers=self._auth_headers(ip),
                        timeout=aiohttp.ClientTimeout(total=2),
                    ) as r:
                        if r.status == 200:
                            data = await r.json(content_type=None)
                            codec = data.get("codec", "")
                            fr = data.get("frameRate", "")
                            fmt = " ".join(p for p in [codec, fr] if p)
                except Exception:
                    pass
        except Exception as e:
            logger.warning(f"BlackmagicDriver.get_info({ip}): {e}")
        return CameraInfo(model=model, title=title, version=version, fmt=fmt)

    # --------------------------------------------------------- get_snapshot

    async def get_snapshot(self, ip: str) -> bytes | None:
        """BMD REST v1 has no snapshot or MJPEG endpoint."""
        return None

    # ------------------------------------------------------------ sync_time

    async def sync_time(self, ip: str, username: str, password: str) -> bool:
        """BMD REST v1 does not expose a clock-set endpoint."""
        return False

    # ---------------------------------------------------- get_full_state

    async def get_full_state(self, ip: str) -> dict:
        """
        Fetch all controllable BMD properties concurrently.
        Missing or unsupported endpoints return None for their keys.
        """
        headers = self._auth_headers(ip)

        endpoints = [
            f"{_BASE}/system/format",
            f"{_BASE}/lens",
            f"{_BASE}/video/whiteBalance",
            f"{_BASE}/video/whiteBalanceTint",
            f"{_BASE}/video/gain",
            f"{_BASE}/video/iso",
            f"{_BASE}/video/shutter",
            f"{_BASE}/video/ndFilter",
            f"{_BASE}/video/autoExposure",
            f"{_BASE}/colorCorrection/lift",
            f"{_BASE}/colorCorrection/gamma",
            f"{_BASE}/colorCorrection/gain",
            f"{_BASE}/colorCorrection/offset",
            f"{_BASE}/colorCorrection/contrast",
            f"{_BASE}/colorCorrection/color",
            f"{_BASE}/colorCorrection/lumaContribution",
            f"{_BASE}/transports/0/record",
            f"{_BASE}/transports/0/timecode",
            f"{_BASE}/media/workingset",
            f"{_BASE}/presets",
        ]

        async def _get(session: aiohttp.ClientSession, path: str) -> tuple[str, dict | None]:
            try:
                async with session.get(
                    f"http://{ip}{path}",
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=2),
                ) as r:
                    if r.status == 200:
                        return path, await r.json(content_type=None)
            except Exception:
                pass
            return path, None

        async with aiohttp.ClientSession() as session:
            results = await asyncio.gather(*[_get(session, p) for p in endpoints])

        state: dict = {}
        for path, data in results:
            key = path.replace(f"{_BASE}/", "").replace("/", "_")
            state[key] = data

        # Compute convenient fields from raw data
        ts_raw = (state.get("transports_0_timecode") or {}).get("timecode")
        state["timecode_display"] = _bcd_to_timecode(ts_raw) if ts_raw is not None else "--:--:--:--"

        drive_remaining = None
        ws = state.get("media_workingset") or {}
        for slot in ws.get("workingset", []):
            if not slot:
                continue
            secs = slot.get("recordingTimeAvailable")
            if secs is not None:
                drive_remaining = int(secs)
                break
        state["drive_remaining_seconds"] = drive_remaining
        state["drive_remaining_display"] = _fmt_drive(drive_remaining)

        return state

    # --------------------------------------------------- get_extended_info

    async def get_extended_info(self, ip: str) -> dict:
        """Lightweight summary: recording state, drive remaining, lens."""
        result: dict = {
            "recording": False,
            "transport_mode": "",
            "drive_remaining": None,
            "iris_normalised": None,
            "iris_stop": None,
            "zoom_normalised": None,
            "zoom_focal_length": None,
            "focus_normalised": None,
        }
        headers = self._auth_headers(ip)

        async with aiohttp.ClientSession() as session:
            for path, handler in [
                (f"{_BASE}/transports/0", lambda d: result.update({"transport_mode": d.get("mode", "")})),
                (f"{_BASE}/transports/0/record", lambda d: result.update({"recording": bool(d.get("recording", False))})),
                (f"{_BASE}/lens", lambda d: result.update({
                    "iris_normalised": d.get("iris", {}).get("normalised"),
                    "iris_stop": d.get("iris", {}).get("apertureStop"),
                    "zoom_normalised": d.get("zoom", {}).get("normalised"),
                    "zoom_focal_length": d.get("zoom", {}).get("focalLength"),
                    "focus_normalised": d.get("focus", {}).get("normalised"),
                })),
            ]:
                try:
                    async with session.get(
                        f"http://{ip}{path}", headers=headers,
                        timeout=aiohttp.ClientTimeout(total=2),
                    ) as r:
                        if r.status == 200:
                            handler(await r.json(content_type=None))
                except Exception:
                    pass

            try:
                async with session.get(
                    f"http://{ip}{_BASE}/media/workingset", headers=headers,
                    timeout=aiohttp.ClientTimeout(total=2),
                ) as r:
                    if r.status == 200:
                        d = await r.json(content_type=None)
                        for slot in d.get("workingset", []):
                            if not slot:
                                continue
                            secs = slot.get("recordingTimeAvailable")
                            if secs is not None:
                                result["drive_remaining"] = int(secs)
                                break
            except Exception:
                pass

        return result

    # --------------------------------------------------- get_recording_status

    async def get_recording_status(self, ip: str) -> dict:
        """
        Lightweight poll for dashboard warning banner.
        Returns {recording: bool, drive_used_pct: float|None}.
        drive_used_pct is 0–100; None if workingset unavailable.
        """
        result: dict = {"recording": False, "drive_used_pct": None}
        headers = self._auth_headers(ip)
        try:
            async with aiohttp.ClientSession() as session:
                try:
                    async with session.get(
                        f"http://{ip}{_BASE}/transports/0/record",
                        headers=headers, timeout=aiohttp.ClientTimeout(total=2),
                    ) as r:
                        if r.status == 200:
                            d = await r.json(content_type=None)
                            result["recording"] = bool(d.get("recording", False))
                except Exception:
                    pass
                try:
                    async with session.get(
                        f"http://{ip}{_BASE}/media/workingset",
                        headers=headers, timeout=aiohttp.ClientTimeout(total=2),
                    ) as r:
                        if r.status == 200:
                            d = await r.json(content_type=None)
                            for slot in d.get("workingset", []):
                                if not slot:
                                    continue
                                total = slot.get("totalSpace", 0)
                                remaining = slot.get("remainingSpace", total)
                                if total and total > 0:
                                    result["drive_used_pct"] = round((1 - remaining / total) * 100, 1)
                                break
                except Exception:
                    pass
        except Exception:
            pass
        return result

    # ------------------------------------------------------- set_recording

    async def set_recording(self, ip: str, recording: bool) -> bool:
        try:
            async with aiohttp.ClientSession() as session:
                async with session.put(
                    f"http://{ip}{_BASE}/transports/0/record",
                    json={"recording": recording},
                    headers=self._auth_headers(ip),
                    timeout=aiohttp.ClientTimeout(total=3),
                ) as r:
                    return r.status in (200, 204)
        except Exception as e:
            logger.warning(f"BlackmagicDriver.set_recording({ip}, {recording}): {e}")
            return False

    # ----------------------------------------------- generic REST proxy

    async def api_get(self, ip: str, path: str) -> tuple[int, dict]:
        """GET any BMD REST endpoint. Returns (status_code, body_dict)."""
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"http://{ip}{_BASE}/{path.lstrip('/')}",
                    headers=self._auth_headers(ip),
                    timeout=aiohttp.ClientTimeout(total=3),
                ) as r:
                    try:
                        body = await r.json(content_type=None)
                    except Exception:
                        body = {"raw": await r.text()}
                    return r.status, body
        except asyncio.TimeoutError:
            return 504, {"error": "timeout"}
        except Exception as e:
            return 502, {"error": str(e)}

    async def api_put(self, ip: str, path: str, body: dict) -> tuple[int, dict]:
        """PUT any BMD REST endpoint. Returns (status_code, body_dict)."""
        try:
            async with aiohttp.ClientSession() as session:
                async with session.put(
                    f"http://{ip}{_BASE}/{path.lstrip('/')}",
                    json=body,
                    headers=self._auth_headers(ip),
                    timeout=aiohttp.ClientTimeout(total=3),
                ) as r:
                    try:
                        resp_body = await r.json(content_type=None)
                    except Exception:
                        resp_body = {}
                    return r.status, resp_body
        except asyncio.TimeoutError:
            return 504, {"error": "timeout"}
        except Exception as e:
            return 502, {"error": str(e)}

    # ------------------------------------------------------------ helpers

    def _auth_headers(self, ip: str = "") -> dict:
        if ip:
            import app.state as _state
            for cams in _state.location_map.values():
                for cam in cams:
                    if cam.get("url") == ip and cam.get("auth_token"):
                        return {"Authorization": f"Bearer {cam['auth_token']}"}
        if _DEFAULT_TOKEN:
            return {"Authorization": f"Bearer {_DEFAULT_TOKEN}"}
        return {}


# ── Helpers ───────────────────────────────────────────────────────────────────

def _bcd_to_timecode(bcd: int) -> str:
    """Convert BMD BCD timecode integer to HH:MM:SS:FF string."""
    try:
        ff = (bcd & 0xFF)
        ss = ((bcd >> 8) & 0xFF)
        mm = ((bcd >> 16) & 0xFF)
        hh = ((bcd >> 24) & 0xFF)
        return f"{_bcd_byte(hh):02d}:{_bcd_byte(mm):02d}:{_bcd_byte(ss):02d}:{_bcd_byte(ff):02d}"
    except Exception:
        return "--:--:--:--"


def _bcd_byte(b: int) -> int:
    return ((b >> 4) & 0xF) * 10 + (b & 0xF)


def _fmt_drive(seconds: int | None) -> str:
    if seconds is None:
        return "—"
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m"
    if m:
        return f"{m}m {s:02d}s"
    return f"{s}s"
