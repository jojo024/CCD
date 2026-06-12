# Adding a New Camera Type

This guide covers adding support for a new camera brand (Sony FR7, Blackmagic Studio Camera Micro, etc.).

---

## 1. Create the driver class

Create `app/cameras/<brand>.py` and implement all five methods from `CameraDriver`:

```python
# app/cameras/sony.py
from app.cameras.base import CameraDriver, CameraInfo
from app.log import logger
import asyncio, aiohttp

class SonyDriver(CameraDriver):

    async def ping(self, ip: str) -> tuple[bool, int | None]:
        import time
        try:
            start = time.perf_counter()
            async with aiohttp.ClientSession() as s:
                async with s.get(f"http://{ip}/command/inquiry.cgi?inq=system",
                                 timeout=aiohttp.ClientTimeout(total=1)) as r:
                    return r.status == 200, int((time.perf_counter() - start) * 1000)
        except Exception:
            return False, None

    async def send_command(self, ip: str, command: str) -> dict:
        # command is a JSON-serialisable string produced by SonyController.translate()
        ...

    async def get_info(self, ip: str) -> CameraInfo:
        model, title, version = "", "", ""
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(f"http://{ip}/command/inquiry.cgi?inq=system",
                                 timeout=aiohttp.ClientTimeout(total=1)) as r:
                    if r.status == 200:
                        for line in (await r.text()).splitlines():
                            if "ModelName=" in line:   model   = line.split("=")[1].strip()
                            if "SoftVersion=" in line: version = line.split("=")[1].strip()
                async with s.get(f"http://{ip}/command/inquiry.cgi?inq=network",
                                 timeout=aiohttp.ClientTimeout(total=1)) as r:
                    if r.status == 200:
                        for line in (await r.text()).splitlines():
                            if "CameraName=" in line:  title = line.split("=")[1].strip()
        except Exception as e:
            logger.warning(f"SonyDriver.get_info({ip}): {e}")
        return CameraInfo(model=model, title=title, version=version)

    async def get_snapshot(self, ip: str) -> bytes | None:
        # Sony FR7 does not have an MJPEG endpoint — implement if hardware capture is available
        return None

    async def sync_time(self, ip: str, username: str, password: str) -> bool:
        from datetime import datetime
        from requests.auth import HTTPDigestAuth
        import requests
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
```

**Rules for all drivers:**
- Drivers are **stateless** — no instance variables, no imports from `app/state.py`
- All five methods must **never raise** — catch exceptions and return safe defaults
- Use `asyncio.to_thread()` for any blocking calls (`requests.post`, etc.)
- Log via `from app.log import logger` only — do not call `log_event()` (that is a service-layer concern)

---

## 2. Register the driver

In `app/cameras/__init__.py`, import and add to `_registry`:

```python
from app.cameras.sony import SonyDriver

_registry: dict[str, CameraDriver] = {
    "panasonic": PanasonicDriver(),
    "sony": SonyDriver(),         # add this line
}
```

---

## 3. Map CSV camera types

In `app/db_models.py`, add the raw `Cam Type` CSV value(s) to `CAM_TYPE_TO_DRIVER`:

```python
CAM_TYPE_TO_DRIVER: dict[str, str] = {
    "150": "panasonic",
    "FR7": "sony",        # add this
}
```

In `CameraSetup.csv`, set the `Cam Type` column to `FR7` for Sony cameras.

---

## 4. Add a command translator (if needed)

If the camera uses a different command language, create `controllers/<brand>_controller.py`:

```python
# controllers/sony_controller.py
class SonyController:
    def translate(self, command: dict) -> str:
        if command["type"] == "move" and command["action"] == "pan":
            return f"/ptzf/absolute?pan={command['value']}"
        raise ValueError(f"Unsupported command: {command}")
```

Register it in `router.py`:

```python
from controllers.sony_controller import SonyController

_controller_map = {
    "panasonic": panasonic_controller,
    "sony": SonyController(),
}
```

---

## 5. Protocol reference

### Sony FR7
- Vendor docs: check Sony developer portal (no PDF in `documentation/` yet)
- Inquiry base: `GET http://{ip}/command/inquiry.cgi?inq=<system|network|...>`
- Time sync: `POST /command/datetime.cgi` — `{"Time": "YYMMDDHHmmSSd", "TimeZone": n}`
  - `d` = weekday (1=Sun, 7=Sat): `(now.weekday() + 1) % 7 + 1`
  - `n` = `(utc_offset_minutes // 30) + 24`
- Auth: HTTP Digest

### Blackmagic Studio Camera Micro
- Vendor docs: `documentation/RESTAPIforBlackmagicCameras.pdf`
- Base URL: `http://{ip}/control/api/v1/`
- Auth: Bearer token (set on camera web UI)
- Key endpoints:
  - `GET /system` — codec format, transport mode
  - `PUT /lens/zoom` — `{"normalised": 0.0–1.0}`
  - `PUT /video/autoExposure` — exposure mode
  - `GET /timecode` — current timecode
- No MJPEG stream — `get_snapshot()` should return `None`
- Time sync: check if `/system/clock` endpoint exists (not documented in v1 API)

---

## 6. Verify the new driver

1. Set `Cam Type` in `CameraSetup.csv` for at least one camera
2. Restart the app — check `/locations` response includes `"camera_type": "sony"` for that camera
3. Check `/camera_status` — camera should appear online if reachable
4. POST to `/camera/control` with a valid command for the new type
5. POST to `/sync_time` — check camera clock updated
6. Check `/snapshot/{ip}` — returns 503 if driver returns None (expected for BMD)
