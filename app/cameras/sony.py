"""
Sony FR7 camera driver.

Protocol:  CGI over HTTP (same inquiry.cgi pattern as older Panasonic, not REST)
Auth:      HTTP Digest
Time sync: POST /command/datetime.cgi

The FR7 does not expose an MJPEG snapshot endpoint — get_snapshot returns None.
send_command accepts JSON-encoded command strings produced by SonyController:
  '{"path": "/command/...", "params": {...}}'
"""

import asyncio
import json
import time
from datetime import datetime

import aiohttp
import requests
from requests.auth import HTTPDigestAuth

from app.cameras.base import CameraDriver, CameraInfo
from app.log import log_error, log_event, logger


def _get_credentials(ip: str) -> tuple[str, str]:
    """Return (username, password) stored for this camera IP, or ('', '')."""
    import app.state as _state
    for cams in _state.location_map.values():
        for cam in cams:
            if cam.get("url") == ip:
                return cam.get("username", ""), cam.get("password", "")
    return "", ""


class SonyDriver(CameraDriver):

    # ------------------------------------------------------------------ ping

    async def ping(self, ip: str) -> tuple[bool, int | None]:
        try:
            start = time.perf_counter()
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"http://{ip}/command/inquiry.cgi?inq=system",
                    timeout=aiohttp.ClientTimeout(total=1),
                ) as r:
                    latency = int((time.perf_counter() - start) * 1000)
                    # Any HTTP response (including 401 for Digest-auth endpoints)
                    # means the camera's web server is up — treat as online.
                    return r.status < 500, latency
        except Exception:
            return False, None

    # ------------------------------------------------------- send_command

    async def send_command(self, ip: str, command: str) -> dict:
        """
        command is a JSON string: {"path": "/command/...", "params": {"key": "val"}}
        Sent as an HTTP GET with query params to http://{ip}{path}?key=val&...
        """
        try:
            cmd = json.loads(command)
        except Exception:
            return {"error": f"Invalid Sony command format: {command!r}"}

        path = cmd.get("path", "")
        params = cmd.get("params", {})

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"http://{ip}{path}",
                    params=params,
                    timeout=aiohttp.ClientTimeout(total=3),
                ) as r:
                    text = await r.text()
                    return {"status": "success", "response": text.strip()}
        except asyncio.TimeoutError:
            return {"error": "timeout"}
        except Exception as e:
            return {"error": "request failed", "details": str(e)}

    # ------------------------------------------------------------ get_info

    async def get_info(self, ip: str) -> CameraInfo:
        """
        Sony FR7 uses the same inquiry.cgi pattern as Panasonic UE-series.
        HTTP Digest auth is used when username/password are stored for this camera.
        Falls back to unauthenticated (may return 401 on auth-protected units).
        If CGI inquiry fails entirely, 'Sony FR7' is returned as default model so
        the dashboard always shows something meaningful for Sony-type cameras.
        """
        model, title, version = "Sony FR7", "", ""
        user, pwd = _get_credentials(ip)
        auth = HTTPDigestAuth(user, pwd) if user else None

        def _parse(text: str) -> dict:
            result = {}
            # Sony CGI responses use & as delimiter (query-string style), not newlines
            for part in text.replace("&", "\n").splitlines():
                if "=" in part:
                    k, _, v = part.partition("=")
                    result[k.strip()] = v.strip()
            return result

        try:
            for endpoint, keys in [
                ("/command/inquiry.cgi?inq=system",  ["ModelName", "SoftVersion"]),
                ("/command/inquiry.cgi?inq=network", ["CameraName"]),
            ]:
                try:
                    # Use a browser User-Agent — Sony cameras return 403 to
                    # python-requests default UA even on publicly readable endpoints.
                    # Try unauthenticated first; retry with Digest only on 401.
                    _headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
                    used_auth = False
                    r = await asyncio.to_thread(
                        requests.get,
                        f"http://{ip}{endpoint}",
                        headers=_headers,
                        timeout=2,
                    )
                    if r.status_code == 401 and auth:
                        r = await asyncio.to_thread(
                            requests.get,
                            f"http://{ip}{endpoint}",
                            headers=_headers,
                            auth=auth,
                            timeout=2,
                        )
                        used_auth = True
                    log_event(
                        "Sony get_info",
                        f"{ip} {endpoint}: HTTP {r.status_code} "
                        f"auth={'digest' if used_auth else 'none'} "
                        f"body={r.text[:120]!r}",
                    )
                    if r.status_code == 200:
                        parsed = _parse(r.text)
                        if "ModelName" in keys:
                            detected = parsed.get("ModelName") or parsed.get("Model") or parsed.get("ProductName")
                            if detected:
                                model = detected
                        if "SoftVersion" in keys:
                            ver = parsed.get("SoftVersion") or parsed.get("FirmwareVersion") or parsed.get("Version")
                            if ver:
                                version = ver
                        if "CameraName" in keys:
                            name = parsed.get("CameraName") or parsed.get("DeviceName")
                            if name:
                                title = name
                except Exception as exc:
                    log_error("Sony get_info", f"{ip} {endpoint}: {exc}")
        except Exception as e:
            log_error("Sony get_info", f"{ip}: {e}")

        return CameraInfo(model=model, title=title, version=version)

    # --------------------------------------------------------- get_snapshot

    async def get_snapshot(self, ip: str) -> bytes | None:
        """Sony FR7 has no MJPEG stream endpoint."""
        return None

    # ------------------------------------------------------------ sync_time

    async def sync_time(self, ip: str, username: str = "", password: str = "") -> bool:
        """
        FR7 time sync: POST /command/datetime.cgi
        Payload: Time=YYMMDDHHmmSSd  (d = weekday, 1=Sun…7=Sat)
                 TimeZone=n          (n = (utc_offset_minutes // 30) + 24)
        """
        # Use stored credentials if caller didn't provide any
        if not username:
            username, password = _get_credentials(ip)

        now = datetime.now().astimezone()
        offset_minutes = int(now.utcoffset().total_seconds() // 60)
        tz_code = (offset_minutes // 30) + 24
        weekday = (now.weekday() + 1) % 7 + 1
        time_str = now.strftime(f"%y%m%d%H%M%S{weekday}")

        auth = HTTPDigestAuth(username, password) if username else None
        try:
            r = await asyncio.to_thread(
                requests.post,
                f"http://{ip}/command/datetime.cgi",
                data={"Time": time_str, "TimeZone": tz_code},
                auth=auth,
                timeout=3,
            )
            return r.status_code == 200
        except Exception as e:
            logger.warning(f"SonyDriver.sync_time({ip}): {e}")
            return False
