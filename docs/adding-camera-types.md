# Adding a New Camera Type

Three camera types are already implemented: `panasonic`, `sony`, and `blackmagic`.
This guide explains how to add a fourth (or more) and documents what was done for each existing type.

---

## Existing implementations

| Type key | Driver file | Controller | Notes |
|---|---|---|---|
| `panasonic` | `app/cameras/panasonic.py` | `controllers/panasonic_controller.py` | Full support: ping, control, info, snapshot, time sync |
| `sony` | `app/cameras/sony.py` | `controllers/sony_controller.py` | No snapshot (FR7 has no MJPEG endpoint) |
| `blackmagic` | `app/cameras/blackmagic.py` | `controllers/blackmagic_controller.py` | No snapshot, no time sync (v1 REST API limitation) |

---

## Steps to add a new type

### 1. Create the driver

Create `app/cameras/<brand>.py` subclassing `CameraDriver`:

```python
from app.cameras.base import CameraDriver, CameraInfo
from app.log import logger
import aiohttp, asyncio, time

class MyBrandDriver(CameraDriver):

    async def ping(self, ip: str) -> tuple[bool, int | None]:
        try:
            start = time.perf_counter()
            async with aiohttp.ClientSession() as s:
                async with s.get(f"http://{ip}/status",
                                 timeout=aiohttp.ClientTimeout(total=1)) as r:
                    return r.status == 200, int((time.perf_counter() - start) * 1000)
        except Exception:
            return False, None

    async def send_command(self, ip: str, command: str) -> dict:
        # Parse the command string produced by your controller's translate()
        ...

    async def get_info(self, ip: str) -> CameraInfo:
        # Query model, title, version, video format from the camera
        ...
        return CameraInfo(model=model, title=title, version=version, fmt=fmt)

    async def get_snapshot(self, ip: str) -> bytes | None:
        # Return JPEG bytes, or None if the camera has no snapshot endpoint
        ...

    async def sync_time(self, ip: str, username: str, password: str) -> bool:
        # Set camera clock; return True on success, False on failure/unsupported
        ...
```

**Rules for every driver:**
- **Stateless** — no instance variables, no imports from `app/state.py`
- **Never raise** — all five methods must catch exceptions and return safe defaults
- **Blocking calls** — wrap `requests.*` with `asyncio.to_thread()`:
  `r = await asyncio.to_thread(requests.post, url, data=payload, timeout=3)`
- **Logging** — use `from app.log import logger` (not `log_event()`, which is a service concern)

### 2. Register the driver

`app/cameras/__init__.py`:
```python
from app.cameras.mybrand import MyBrandDriver

_registry: dict[str, CameraDriver] = {
    "panasonic": PanasonicDriver(),
    "sony":      SonyDriver(),
    "blackmagic": BlackmagicDriver(),
    "mybrand":   MyBrandDriver(),   # add this
}
```

### 3. Map CSV camera types

`app/db_models.py`:
```python
CAM_TYPE_TO_DRIVER: dict[str, str] = {
    "150": "panasonic",
    "FR7": "sony",
    "MICRO": "blackmagic",
    "XYZ": "mybrand",       # add your Cam Type CSV value
}
```

In `CameraSetup.csv`, set `Cam Type` to `XYZ` for any camera of this brand.

### 4. Create a command translator

`controllers/mybrand_controller.py`:
```python
class MyBrandController:
    def translate(self, command: dict) -> str:
        t, action, value = command["type"], command.get("action"), command.get("value")
        if t == "move" and action == "zoom":
            return f"some-protocol-string-for-zoom-{value}"
        raise ValueError(f"MyBrandController: unsupported command {command}")
```

Register in `router.py`:
```python
from controllers.mybrand_controller import MyBrandController
_controller_map = {
    ...,
    "mybrand": MyBrandController(),
}
```

### 5. Verify

1. Add a camera to `CameraSetup.csv` with your new `Cam Type` value
2. Restart the app — `GET /locations` should include `"camera_type": "mybrand"`
3. `GET /camera_status` — camera appears with online/offline status
4. `POST /camera/control` — send a command, check the response
5. `POST /sync_time` — check camera clock (if supported)
6. `GET /snapshot/{ip}` — returns 503 if driver returns None (expected for Sony/BMD)

---

## Protocol reference

### Panasonic PTZ (AW-UE150, AW-UE70, AW-HE130, AW-HR140)
- **Control:** `GET http://{ip}/cgi-bin/aw_cam?cmd=<cmd>&res=1` (general) or `aw_ptz` (PTZ, cmd starts with `#`)
- **Info:** `GET /live/camdata.html` (legacy), `GET /command/inquiry.cgi?inq=system|network` (modern), `GET /cgi-bin/aw_cam?cmd=QSV`
- **Snapshot:** `GET /cgi-bin/mjpeg?resolution=192x1080&quality=1` — extract first JPEG frame from stream
- **Time sync (UE150/UE70):** `POST /cgi-bin/date_time` — `date_hour`, `date_min`, `date_sec`, `date_year`, `date_month`, `date_day`, `timezone`
- **Time sync (HE130/HR140):** `POST /cgi-bin/set_basic` — `set_hour`, `set_minute`, `set_second`, `set_year`, `set_month`, `set_day`, `timezone`, `set_time=1`
- **Auth:** HTTP Digest
- Timezone code: `(utc_offset_minutes // 30) + 24`

### Sony FR7
- **Info:** `GET /command/inquiry.cgi?inq=system` → `ModelName=`, `SoftVersion=`; `?inq=network` → `CameraName=`
- **Time sync:** `POST /command/datetime.cgi` — `{"Time": "YYMMDDHHmmSSd", "TimeZone": n}`
  - `d` = day-of-week (1=Sun … 7=Sat): `(now.weekday() + 1) % 7 + 1`
  - `n` = timezone code (same formula as Panasonic)
- **Snapshot:** Not available
- **Auth:** HTTP Digest (standard challenge-response via `requests.auth.HTTPDigestAuth`)
- Vendor docs: Sony developer portal (no PDF in `documentation/` yet)

#### Sony FR7 quirks — read before touching the driver

**1. The `Referer` header is mandatory and must be lowercase.**
nginx on the FR7 does a case-sensitive string comparison between the `Referer` header and the request `Host` header. `requests` always lowercases the URL hostname (RFC 3986 §3.2.2), so `Host` is always lowercase. If the camera's hostname is stored in the DB with mixed case (e.g. `Cat.camera.site.io`), our manually-set `Referer: http://Cat.camera.site.io/` won't match `Host: cat.camera.site.io` and nginx returns **403 before auth is evaluated** — no `WWW-Authenticate` header is included, making it look like an auth problem.
**Rule:** always use `ip.lower()` when constructing the `Referer` header. See `_make_session()` in `app/cameras/sony.py`.

**2. Standard HTTP Digest challenge-response is the correct auth method.**
`requests.auth.HTTPDigestAuth` works correctly: it sends the first request unauthenticated, receives the camera's `401 + WWW-Authenticate` (with the real realm and a fresh nonce), then resends with the correct hash. This avoids hardcoding the realm, which varies across firmware versions.

**3. Some older firmware closes the connection before the 401 challenge.**
For these cameras, `HTTPDigestAuth` fails with a `ConnectionError` because there is no 401 response to process. `_request()` in `sony.py` catches this and retries with `PreemptiveDigestAuth` (hardcoded `realm="Sony"`, static nonce). If preemptive auth also fails with 403, the realm is wrong for that firmware — the only fix is to capture the `WWW-Authenticate` header from a 401 using a different client (e.g. Insomnia) and update the hardcoded realm.

**4. Some info endpoints require no auth at all.**
`inquiry.cgi?inq=system` returns 200 with full data when the correct `Referer` is present and no auth is sent. Auth is only enforced on control/write endpoints. This means cameras without credentials stored in the DB will still report model info correctly.

### Blackmagic Studio Camera Micro
- **Base URL:** `http://{ip}/control/api/v1/`
- **Auth:** Bearer token — set `BMD_API_TOKEN` env var (configured on camera web UI)
- **Info:** `GET /system` → codec format; `GET /video` → frame rate
- **Control (zoom):** `PUT /lens/zoom {"normalised": 0.0–1.0}`
- **Control (focus):** `PUT /lens/focus {"normalised": 0.0–1.0}`
- **Control (iris):** `PUT /lens/iris {"normalised": 0.0–1.0}`
- **Control (gain):** `PUT /video/gain {"gain": dB_value}`
- **Control (shutter):** `PUT /video/shutterAngle {"shutterAngle": degrees}`
- **Control (record):** `PUT /transports/0/record {"enable": true|false}`
- **Snapshot:** Not available
- **Time sync:** Not available in REST v1
- Full reference: `documentation/RESTAPIforBlackmagicCameras.pdf`
