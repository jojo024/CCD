# Adding a New Camera Type

This guide walks through adding a new camera driver (e.g. Sony FR7 or
Blackmagic Design Studio Camera Micro) to CCD.

## Overview

Every camera type needs three things:
1. A **driver** (`app/cameras/<brand>.py`) implementing `CameraDriver`
2. Registered in the **driver registry** (`app/cameras/__init__.py`)
3. A **type key** mapped in `app/db_models.py` (`CAM_TYPE_TO_DRIVER`)

Optionally, if the camera uses a different command syntax (e.g. REST instead
of CGI strings), you also need a **translator** in `controllers/`.

---

## Step 1 — Create the driver file

Copy this skeleton to `app/cameras/<brand>.py`:

```python
from app.cameras.base import CameraDriver, CameraInfo
from app.log import logger


class MyBrandDriver(CameraDriver):

    async def ping(self, ip: str) -> tuple[bool, int | None]:
        # Return (True, latency_ms) if reachable, (False, None) if not.
        ...

    async def send_command(self, ip: str, command: str) -> dict:
        # Send a pre-built command string from the translator.
        # Return {"status": "success", "response": ...} or {"error": ...}.
        ...

    async def get_info(self, ip: str) -> CameraInfo:
        # Query model, title, firmware version, current video format.
        # Never raise — return empty CameraInfo on failure.
        ...

    async def get_snapshot(self, ip: str) -> bytes | None:
        # Return raw JPEG bytes or None.
        ...

    async def sync_time(self, ip: str, username: str, password: str) -> bool:
        # Set camera clock to system time. Return True on success.
        ...
```

**Key rules for drivers:**
- Drivers are **stateless** — no instance variables, no imports from `app.state`.
  All caching lives in the service layer.
- Each method should **never raise** to the caller — catch and log internally,
  return a safe default (`False`, `None`, `{"error": ...}`).
- Use `aiohttp` for async HTTP. Avoid the blocking `requests` library inside
  async methods (use `asyncio.to_thread(requests.get, ...)` if you must).

---

## Step 2 — Register the driver

In `app/cameras/__init__.py`, import and add to `_registry`:

```python
from app.cameras.mybrand import MyBrandDriver

_registry: dict[str, CameraDriver] = {
    "panasonic": PanasonicDriver(),
    "mybrand": MyBrandDriver(),   # ← add this
}
```

---

## Step 3 — Map CSV Cam Type values

In `app/db_models.py`, add the mapping so cameras imported from CSV get the
right driver assigned:

```python
CAM_TYPE_TO_DRIVER: dict[str, str] = {
    "150": "panasonic",
    "FR7": "sony",        # ← example
    "MICRO": "blackmagic",
    "MYTYPE": "mybrand",  # ← add your Cam Type value here
}
```

The `Cam Type` value comes from the `Cam Type` column in `CameraSetup.csv`.
Existing rows already in the DB won't change until the CSV is re-imported.
To migrate existing cameras, either re-upload the CSV or update the DB directly.

---

## Step 4 — (Optional) Add a command translator

If your camera uses a different protocol (REST, visca-over-IP, etc.) you need
a translator so `router.py` can convert the generic `{type, action, value}`
command format into your camera's protocol string.

Create `controllers/<brand>_controller.py`:

```python
def translate(command: dict) -> str:
    if command["type"] == "move":
        # return your protocol string
        ...
    raise ValueError(f"Unsupported command: {command}")
```

Then register it in `router.py`:

```python
from controllers import mybrand_controller

_controller_map = {
    "panasonic": panasonic_controller,
    "mybrand": mybrand_controller,   # ← add this
}
```

Cameras in the DB must have their `camera_type` matching the driver key AND
their controller type (stored in `Camera.camera_type` or passed in the API
payload) matching the translator key.

---

## Sony FR7 Notes

- Uses `inquiry.cgi?inq=system` and `inquiry.cgi?inq=network` (same as some
  Panasonic models, but different response format).
- Time sync: POST `/command/datetime.cgi` with `Time=YYMMDDHHmmSSd` format
  where `d` is day-of-week (1=Sun).
- No MJPEG endpoint — snapshot requires the REST API or RTSP.
- Reference: documentation folder does not have Sony FR7 CGI spec; check Sony
  developer portal.

## Blackmagic Design Notes

- Full REST API documented in `documentation/RESTAPIforBlackmagicCameras.pdf`.
- Base URL: `http://{ip}/control/api/v1/`
- Auth: HTTP Basic (username/password configured on camera).
- Key endpoints: `/video`, `/lens`, `/colorCorrection`, `/timecode`.
- No MJPEG snapshot — use `/media/workingset` or RTMP.
- Commands are JSON PUT requests, not CGI strings. The translator for BMD
  cameras would return a JSON-serialisable dict, not a plain string, so the
  `send_command` interface may need to accept `str | dict`. Plan accordingly.
