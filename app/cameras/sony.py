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
from app.log import logger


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
                    return r.status == 200, latency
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
        """
        model, title, version = "", "", ""
        try:
            async with aiohttp.ClientSession() as session:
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
            logger.warning(f"SonyDriver.get_info({ip}): {e}")

        return CameraInfo(model=model, title=title, version=version)

    # --------------------------------------------------------- get_snapshot

    async def get_snapshot(self, ip: str) -> bytes | None:
        """Sony FR7 has no MJPEG stream endpoint."""
        return None

    # ------------------------------------------------------------ sync_time

    async def sync_time(self, ip: str, username: str, password: str) -> bool:
        """
        FR7 time sync: POST /command/datetime.cgi
        Payload: Time=YYMMDDHHmmSSd  (d = weekday, 1=Sun…7=Sat)
                 TimeZone=n          (n = (utc_offset_minutes // 30) + 24)
        """
        now = datetime.now().astimezone()
        offset_minutes = int(now.utcoffset().total_seconds() // 60)
        tz_code = (offset_minutes // 30) + 24
        weekday = (now.weekday() + 1) % 7 + 1
        time_str = now.strftime(f"%y%m%d%H%M%S{weekday}")

        try:
            r = await asyncio.to_thread(
                requests.post,
                f"http://{ip}/command/datetime.cgi",
                data={"Time": time_str, "TimeZone": tz_code},
                auth=HTTPDigestAuth(username, password),
                timeout=3,
            )
            return r.status_code == 200
        except Exception as e:
            logger.warning(f"SonyDriver.sync_time({ip}): {e}")
            return False
