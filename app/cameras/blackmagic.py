"""
Blackmagic Design Studio Camera Micro driver.

Protocol:  REST API over HTTP  (documented in documentation/RESTAPIforBlackmagicCameras.pdf)
Base URL:  http://{ip}/control/api/v1/
Auth:      Bearer token (configured on camera web UI, stored in DB or env)

Key endpoints used here:
  GET  /control/api/v1/system          — codecFormat, transportMode, sensorGain
  GET  /control/api/v1/video           — videoFormat (frameRate, offSpeedEnabled, etc.)
  PUT  /control/api/v1/<resource>      — update a resource value
  GET  /control/api/v1/timecode        — current timecode

The BMD REST API does not have a clock-set endpoint in v1; sync_time returns False.
There is no MJPEG endpoint; get_snapshot returns None.

send_command accepts JSON-encoded strings produced by BlackmagicController:
  '{"method": "PUT", "path": "/control/api/v1/lens/zoom", "body": {"normalised": 0.5}}'
"""

import asyncio
import json
import os
import time

import aiohttp

from app.cameras.base import CameraDriver, CameraInfo
from app.log import logger

# Bearer token can be overridden per-deployment via env var.
# Long-term: store per-camera in the DB.
_DEFAULT_TOKEN = os.getenv("BMD_API_TOKEN", "")


class BlackmagicDriver(CameraDriver):

    # ------------------------------------------------------------------ ping

    async def ping(self, ip: str) -> tuple[bool, int | None]:
        try:
            start = time.perf_counter()
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"http://{ip}/control/api/v1/system",
                    headers=self._auth_headers(ip),
                    timeout=aiohttp.ClientTimeout(total=1),
                ) as r:
                    latency = int((time.perf_counter() - start) * 1000)
                    return r.status == 200, latency
        except Exception:
            return False, None

    # ------------------------------------------------------- send_command

    async def send_command(self, ip: str, command: str) -> dict:
        """
        command is a JSON string:
          {"method": "GET|PUT", "path": "/control/api/v1/...", "body": {...}}
        body is optional for GET requests.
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
        """
        BMD REST v1:
          GET /control/api/v1/system  -> {"codecFormat": {...}, "videoFormat": {...}}
          GET /control/api/v1/video   -> {"videoFormat": {"frameRate": "25", ...}}
        Model name is not available via the REST API v1 — set statically.
        """
        model, fmt = "Blackmagic Studio Camera", ""
        try:
            async with aiohttp.ClientSession() as session:
                try:
                    async with session.get(
                        f"http://{ip}/control/api/v1/system",
                        headers=self._auth_headers(ip),
                        timeout=aiohttp.ClientTimeout(total=1),
                    ) as r:
                        if r.status == 200:
                            data = await r.json()
                            # Extract codec and video format for the fmt field
                            codec = data.get("codecFormat", {})
                            codec_name = codec.get("codec", "")
                            if codec_name:
                                fmt = codec_name
                except Exception:
                    pass

                try:
                    async with session.get(
                        f"http://{ip}/control/api/v1/video",
                        headers=self._auth_headers(ip),
                        timeout=aiohttp.ClientTimeout(total=1),
                    ) as r:
                        if r.status == 200:
                            data = await r.json()
                            vf = data.get("videoFormat", {})
                            frame_rate = vf.get("frameRate", "")
                            if frame_rate and fmt:
                                fmt = f"{fmt} {frame_rate}"
                            elif frame_rate:
                                fmt = frame_rate
                except Exception:
                    pass

        except Exception as e:
            logger.warning(f"BlackmagicDriver.get_info({ip}): {e}")

        return CameraInfo(model=model, fmt=fmt)

    # --------------------------------------------------------- get_snapshot

    async def get_snapshot(self, ip: str) -> bytes | None:
        """BMD REST v1 has no snapshot or MJPEG endpoint."""
        return None

    # ------------------------------------------------------------ sync_time

    async def sync_time(self, ip: str, username: str, password: str) -> bool:
        """BMD REST v1 does not expose a clock-set endpoint. Not supported."""
        logger.info(f"BlackmagicDriver.sync_time({ip}): not supported in REST v1")
        return False

    # --------------------------------------------------- get_extended_info

    async def get_extended_info(self, ip: str) -> dict:
        """
        Aggregate extended BMD REST v1 data in a single call:
          - transport mode and recording state
          - active media drive remaining record time
          - lens iris, zoom, focus

        All sub-requests are fire-and-forget: missing endpoints return partial data.
        """
        result: dict = {
            "recording": False,
            "transport_mode": "",
            "drive_remaining": None,   # seconds, or None if unavailable
            "iris_normalised": None,
            "iris_stop": None,
            "zoom_normalised": None,
            "zoom_focal_length": None,
            "focus_normalised": None,
        }
        headers = self._auth_headers(ip)

        async with aiohttp.ClientSession() as session:
            # Transport state + recording flag
            try:
                async with session.get(
                    f"http://{ip}/control/api/v1/transports/0",
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=2),
                ) as r:
                    if r.status == 200:
                        d = await r.json(content_type=None)
                        result["transport_mode"] = d.get("mode", "")
            except Exception:
                pass

            try:
                async with session.get(
                    f"http://{ip}/control/api/v1/transports/0/record",
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=2),
                ) as r:
                    if r.status == 200:
                        d = await r.json(content_type=None)
                        result["recording"] = bool(d.get("recording", False))
            except Exception:
                pass

            # Media / drive remaining time
            try:
                async with session.get(
                    f"http://{ip}/control/api/v1/media/workingset",
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=2),
                ) as r:
                    if r.status == 200:
                        d = await r.json(content_type=None)
                        for slot in d.get("workingset", []):
                            active = slot.get("activeDisk", {})
                            remaining = active.get("remainingRecordTime", {})
                            # remainingRecordTime is an object with frameRate/duration/timecode
                            secs = remaining.get("totalSeconds")
                            if secs is not None:
                                result["drive_remaining"] = int(secs)
                                break
                            # Fallback: parse HH:MM:SS timecode
                            tc = remaining.get("timecode", "")
                            if tc:
                                parts = tc.split(":")
                                if len(parts) >= 3:
                                    try:
                                        result["drive_remaining"] = (
                                            int(parts[0]) * 3600
                                            + int(parts[1]) * 60
                                            + int(parts[2])
                                        )
                                    except ValueError:
                                        pass
                                break
            except Exception:
                pass

            # Lens data
            try:
                async with session.get(
                    f"http://{ip}/control/api/v1/lens",
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=2),
                ) as r:
                    if r.status == 200:
                        d = await r.json(content_type=None)
                        iris = d.get("iris", {})
                        zoom = d.get("zoom", {})
                        focus = d.get("focus", {})
                        result["iris_normalised"] = iris.get("normalised")
                        result["iris_stop"] = iris.get("apertureStop")
                        result["zoom_normalised"] = zoom.get("normalised")
                        result["zoom_focal_length"] = zoom.get("focalLength")
                        result["focus_normalised"] = focus.get("normalised")
            except Exception:
                pass

        return result

    # ------------------------------------------------------- set_recording

    async def set_recording(self, ip: str, recording: bool) -> bool:
        """Start (recording=True) or stop (recording=False) recording via REST v1."""
        try:
            async with aiohttp.ClientSession() as session:
                async with session.put(
                    f"http://{ip}/control/api/v1/transports/0/record",
                    json={"recording": recording},
                    headers=self._auth_headers(ip),
                    timeout=aiohttp.ClientTimeout(total=3),
                ) as r:
                    return r.status in (200, 204)
        except Exception as e:
            logger.warning(f"BlackmagicDriver.set_recording({ip}, {recording}): {e}")
            return False

    # ------------------------------------------------------------ helpers

    def _auth_headers(self, ip: str = "") -> dict:
        """
        Item 8: Per-camera bearer token.
        Checks location_map for a camera-specific auth_token first;
        falls back to the BMD_API_TOKEN environment variable.
        """
        if ip:
            import app.state as _state
            for cams in _state.location_map.values():
                for cam in cams:
                    if cam.get("url") == ip and cam.get("auth_token"):
                        return {"Authorization": f"Bearer {cam['auth_token']}"}
        if _DEFAULT_TOKEN:
            return {"Authorization": f"Bearer {_DEFAULT_TOKEN}"}
        return {}
