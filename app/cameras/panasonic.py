"""
Panasonic PTZ camera driver.

Covers: AW-UE150, AW-UE70, AW-HE130, AW-HR140.
Protocol: HTTP GET to /cgi-bin/aw_cam or /cgi-bin/aw_ptz endpoints.
Auth:     HTTP Digest (username/password set on camera web UI).

Command strings starting with '#' go to aw_ptz; everything else to aw_cam.
"""

import io
import time
import asyncio
from datetime import datetime
from urllib.parse import quote

import aiohttp
import requests
from requests.auth import HTTPDigestAuth
from PIL import Image

from app.cameras.base import CameraDriver, CameraInfo
from app.log import logger


# Panasonic #RER error code table — response format: rER[XX] where XX is 2 hex digits.
# Source: Panasonic PTZ Camera protocol specification, Maintenance section.
_RER_ERRORS: dict[str, str] = {
    "00": "Normal",
    "03": "Motor Driver Error",
    "04": "Pan Sensor Error",
    "05": "Tilt Sensor Error",
    "06": "Controller RX Overrun Error",
    "07": "Controller RX Framing Error",
    "08": "Network RX Overrun Error",
    "09": "Network RX Framing Error",
    "17": "Controller RX Command Buffer Overflow",
    "19": "Network RX Command Buffer Overflow",
    "21": "System Error",
    "22": "Spec Limit Over",
    "23": "FPGA Config Error",
    "24": "NET Life-monitoring Error",
    "25": "BE Life-monitoring Error",
    "26": "IF/BE UART Buffer Overflow",
    "28": "IF/BE UART Framing Error",
    "29": "IF/BE UART Buffer Overflow",
    "31": "CAM Life-monitoring Error",
    "32": "Fan 1 Error",
    "33": "Fan 2 Error",
    "36": "High Temperature Error",
    "40": "Low Temperature Error",
    "41": "Temperature Sensor Error",
    "42": "Lens Initialize Error",
    "50": "PT Initialize Error",
    "52": "MR Level Error",
    "53": "MR Offset Error",
    "54": "Origin Offset Error",
    "55": "Angle MR Sensor Error",
    "56": "Angle MR Sensor Error",
}


async def get_rer_error(ip: str) -> tuple[str, str] | tuple[None, None]:
    """
    Query Panasonic camera for its most recent error via the #RER PTZ command.

    Returns (hex_code, label) e.g. ("00", "Normal") or ("32", "Fan 1 Error").
    Returns (None, None) on timeout or connection failure so callers can skip.

    Note: the camera only reports errors that occurred since last power-on.
    rER00 means no error has occurred in the current session.
    """
    url = f"http://{ip}/cgi-bin/aw_ptz?cmd=%23RER&res=1"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=2)) as r:
                if r.status != 200:
                    return None, None
                text = (await r.text()).strip()
                # Expected: "rER00", "rER03", etc. (prefix "rER" + 2 hex chars)
                if len(text) >= 5 and text[:3].lower() == "rer":
                    code = text[3:5].upper()
                    label = _RER_ERRORS.get(code, f"Unknown error ({code})")
                    return code, label
    except Exception:
        pass
    return None, None


class PanasonicDriver(CameraDriver):

    # ------------------------------------------------------------------ ping

    async def ping(self, ip: str) -> tuple[bool, int | None]:
        try:
            start = time.perf_counter()
            async with aiohttp.ClientSession() as session:
                async with session.get(f"http://{ip}", timeout=aiohttp.ClientTimeout(total=1)) as r:
                    latency = int((time.perf_counter() - start) * 1000)
                    return r.status == 200, latency
        except Exception:
            return False, None

    # ------------------------------------------------------- send_command

    async def send_command(self, ip: str, command: str) -> dict:
        if not ip or not command:
            return {"error": "Missing IP or command"}

        is_ptz = command.startswith("#")
        endpoint = "aw_ptz" if is_ptz else "aw_cam"
        url = f"http://{ip}/cgi-bin/{endpoint}?cmd={quote(command, safe='')}&res=1"

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=3)) as r:
                    text = await r.text()
                    return {"status": "success", "response": text.strip()}
        except asyncio.TimeoutError:
            return {"error": "timeout"}
        except Exception as e:
            return {"error": "request failed", "details": str(e)}

    # ------------------------------------------------------------ get_info

    async def get_info(self, ip: str) -> CameraInfo:
        """
        Panasonic cameras expose info via two mechanisms:
          - Legacy: GET /live/camdata.html  (OID, TITLE, OSA:87 lines)
          - Modern: GET /command/inquiry.cgi?inq=system / ?inq=network
          - Firmware: GET /cgi-bin/aw_cam?cmd=QSV

        We try all three and merge results.
        """
        model, title, version, fmt = "", "", "", ""

        try:
            async with aiohttp.ClientSession() as session:
                # Legacy camdata (AW-HE130 / older models)
                try:
                    async with session.get(
                        f"http://{ip}/live/camdata.html",
                        timeout=aiohttp.ClientTimeout(total=1),
                    ) as r:
                        if r.status == 200:
                            for line in (await r.text()).splitlines():
                                if "OID:" in line:
                                    model = line.split("OID:")[1].strip()
                                elif "TITLE:" in line:
                                    title = line.split("TITLE:")[1].strip()
                                elif "OSA:87:" in line:
                                    fmt = line.split("OSA:87:")[1].strip()
                except Exception:
                    pass

                # Firmware version (all models)
                try:
                    async with session.get(
                        f"http://{ip}/cgi-bin/aw_cam?cmd=QSV&res=1",
                        timeout=aiohttp.ClientTimeout(total=1),
                    ) as r:
                        if r.status == 200:
                            for line in (await r.text()).splitlines():
                                if "OSV:" in line:
                                    version = line.split("OSV:")[1].strip()
                except Exception:
                    pass

                # Modern model + version (AW-UE150 / AW-UE70)
                try:
                    async with session.get(
                        f"http://{ip}/command/inquiry.cgi?inq=system",
                        timeout=aiohttp.ClientTimeout(total=1),
                    ) as r:
                        if r.status == 200:
                            for line in (await r.text()).splitlines():
                                if "ModelName=" in line:
                                    model = line.split("ModelName=")[1].strip()
                                elif "SoftVersion=" in line:
                                    version = line.split("SoftVersion=")[1].strip()
                except Exception:
                    pass

                # Camera name (modern models)
                try:
                    async with session.get(
                        f"http://{ip}/command/inquiry.cgi?inq=network",
                        timeout=aiohttp.ClientTimeout(total=1),
                    ) as r:
                        if r.status == 200:
                            for line in (await r.text()).splitlines():
                                if "CameraName=" in line:
                                    title = line.split("CameraName=")[1].strip()
                except Exception:
                    pass

        except Exception as e:
            logger.warning(f"PanasonicDriver.get_info({ip}): {e}")

        return CameraInfo(model=model, title=title, version=version, fmt=fmt)

    # --------------------------------------------------------- get_snapshot

    async def get_snapshot(self, ip: str) -> bytes | None:
        """Extract the first JPEG frame from the camera's MJPEG stream."""
        url = f"http://{ip}/cgi-bin/mjpeg?resolution=192x1080&quality=1"
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                    buffer = b""
                    async for chunk in resp.content.iter_chunked(1024):
                        buffer += chunk
                        a = buffer.find(b"\xff\xd8")
                        b = buffer.find(b"\xff\xd9")
                        if a != -1 and b != -1:
                            return buffer[a : b + 2]
        except Exception as e:
            logger.warning(f"PanasonicDriver.get_snapshot({ip}): {e}")
        return None

    # ------------------------------------------------------------ sync_time

    async def sync_time(self, ip: str, username: str, password: str) -> bool:
        """
        Panasonic time sync varies by model family:
          - AW-UE150 / AW-UE70: POST /cgi-bin/date_time
          - AW-HE130 / AW-HR140: POST /cgi-bin/set_basic  (different field names)

        We detect the model from get_info() before deciding which endpoint to use.
        All three models accept the same timezone encoding:
          timezone_code = (utc_offset_minutes // 30) + 24
        """
        now = datetime.now().astimezone()
        offset_minutes = int(now.utcoffset().total_seconds() // 60)
        timezone_code = (offset_minutes // 30) + 24

        info = await self.get_info(ip)
        model = info.model.upper()

        if "HE130" in model or "HR140" in model:
            url = f"http://{ip}/cgi-bin/set_basic"
            payload = {
                "set_hour": now.hour, "set_minute": now.minute, "set_second": now.second,
                "set_year": now.year, "set_month": now.month, "set_day": now.day,
                "timezone": timezone_code, "set_time": 1,
            }
        else:
            # AW-UE150, AW-UE70, and generic fallback
            url = f"http://{ip}/cgi-bin/date_time"
            payload = {
                "date_hour": now.hour, "date_min": now.minute, "date_sec": now.second,
                "date_year": now.year, "date_month": now.month, "date_day": now.day,
                "timezone": timezone_code,
            }

        try:
            r = await asyncio.to_thread(
                requests.post, url, data=payload,
                auth=HTTPDigestAuth(username, password), timeout=3,
            )
            return r.status_code == 200
        except Exception as e:
            logger.warning(f"PanasonicDriver.sync_time({ip}): {e}")
            return False
