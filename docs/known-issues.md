# Known Issues & Technical Debt

This file tracks known problems, design decisions, and areas for future improvement.
Updated as issues are discovered or resolved. Bugs fixed in the June 2026 rework are in the Resolved section.

---

## Active Issues

### Blocking HTTP calls inside async route handlers
**Files:** `app/routes/system.py` (`apply_camera_format`, `update_camera_frequency`), `app/routes/cameras.py` (`update_name`)
**Severity:** Medium
**Description:** Several endpoints use `requests.get()` / `requests.post()` (synchronous/blocking) directly inside `async` functions. This freezes the entire FastAPI event loop — all WebSocket updates, other requests, and the status polling loop are paused while each camera responds.
For 100+ cameras with 3–10 s timeouts each, a single `apply_camera_format` call can block the loop for minutes.
**Fix:** Wrap every `requests.*` call inside these handlers with `asyncio.to_thread()`:
```python
r = await asyncio.to_thread(requests.get, url, auth=auth, timeout=5)
```
Or migrate the affected handlers to `aiohttp` (already used in `services/status.py`).
**Workaround:** Run format changes during maintenance windows.

### `sync_time` iterates cameras sequentially, not concurrently
**File:** `app/routes/system.py`
**Severity:** Low
**Description:** The sync_time route loops over cameras one at a time. With 3 s timeouts and 100+ cameras, a full sync takes several minutes. The status polling uses `asyncio.gather()` for the same reason — sync_time should too.
**Fix:**
```python
results = await asyncio.gather(*[
    get_driver(cam.get("camera_type","panasonic")).sync_time(ip, username, password)
    for cams in state.location_map.values()
    for cam in cams
    if state.camera_status_cache.get(cam["url"], {}).get("status") == "online"
])
```

### Admin credentials and session secret not enforced
**File:** `app/routes/auth.py`, `main.py`, `.env.example`
**Severity:** Medium
**Description:** Default credentials (`admin:12345`) and session key (`"super_secret_key"`) are active if `.env` is not configured before deployment. There is no startup check that rejects default values.
**Fix:** On startup, compare `ADMIN_PASSWORD` and `SECRET_KEY` against their defaults and raise a `RuntimeError` if unchanged — unless an explicit `DEV_MODE=true` env var is set.

### Tailwind CSS loaded from CDN on some pages, local file on others
**Files:** `static/index.html`, `static/heatmap.html`, `static/edit.html` use Tailwind CDN (`cdn.tailwindcss.com`); `static/settings.html` uses local `/static/tailwind.min.css`
**Severity:** Low
**Description:** Inconsistent loading means settings.html may render differently if CDN is unavailable (e.g. in an air-gapped network where cameras live). The CDN version is also slightly different from the pinned local version.
**Fix:** Standardise all pages to use the local `tailwind.min.css`. Also update the local file to a current version (`tailwind.min.css` in the repo is likely outdated).

### LRC columns missing from current CSV
**File:** `routers/LRC.py`
**Severity:** Low
**Description:** `LRC.py` reads `SDNO_DESTINATION_ID`, `ROUTER ID`, `CONTROLLER`, `CAMERA` columns. These do not exist in the current `CameraSetup.csv`, so the LRC module loads an empty mapping. LRC routing silently does nothing.
**Fix:** When LRC is needed, extend the CSV with the required columns and re-upload. The `Camera` DB model already has `lrc_destination_id` and `lrc_source_id` fields ready to receive them.

### Camera `name` field empty for all current cameras
**File:** `CameraSetup.csv`
**Severity:** Low
**Description:** The `NAME` column is blank for all 187 cameras. The dashboard shows `CAM NUMBER` as a fallback, which works but is not descriptive in logs or alerts.
**Fix:** Populate the `NAME` column in the CSV. After re-upload the names will propagate through DB → `location_map` → dashboard and logs.

### Blackmagic time sync not supported
**File:** `app/cameras/blackmagic.py`
**Severity:** Low (by design)
**Description:** The BMD REST API v1 does not expose a clock-set endpoint. `BlackmagicDriver.sync_time()` always returns `False`. Running `/sync_time` will report BMD cameras as failed.
**Fix:** Verify whether a newer API version or firmware adds a clock endpoint. Alternatively, use NTP at the network level for BMD cameras.

---

## Resolved Issues

| Date | Issue | Fix |
|---|---|---|
| 2026-06-12 | Double `lifespan()` definition — first one was dead code, silently overwritten | commit `8f1b7a4` |
| 2026-06-12 | `sync_time` compared status dict `{"status":"online"}` to string `"online"` — all cameras skipped | commit `8f1b7a4` |
| 2026-06-12 | `time.sleep(20)` blocking async event loop in `apply_camera_format` | commit `8f1b7a4` |
| 2026-06-12 | `asyncio.create_task()` called from sync `log_event` — crashes outside event loop | commit `8f1b7a4` |
| 2026-06-12 | `connected_clients` and `location_lock` each defined twice — second shadowed first | commit `8f1b7a4` |
| 2026-06-12 | Bare `except:` swallowing `KeyboardInterrupt` and masking real errors | commit `8f1b7a4` |
| 2026-06-12 | `set.remove()` on WebSocket disconnect — raises `KeyError` if client already removed | commit `8f1b7a4` (changed to `discard()`) |
| 2026-06-12 | `main.py` was a 1100-line monolith with no separation of concerns | commit `662379e` (refactored into `app/` package) |
| 2026-06-12 | CSV-only inventory — no schema, no types, concurrent write races | commit `2a1e2d0` (replaced with SQLite via SQLModel) |
| 2026-06-12 | Model-specific protocol logic (`sync_time`, `get_info`, `ping`) scattered in routes and services | commit `2a1e2d0` (consolidated into per-driver classes) |
| 2026-06-13 | SW-P08 / Ember+ / TSL not implemented | commit `df4a1d2` + `latest` (full routing + tally stack) |
| 2026-06-13 | `ccd.db` not persisted across Docker container rebuilds — inventory survived but cached fields were cleared | commit `5b0a502` (added `./ccd.db:/app/ccd.db` volume) |
| 2026-06-13 | `body { opacity: 0 }` in `app.css` had no trigger — `setupDarkMode()` never called `body.classList.add("ready")` so all pages were invisible | commit `637e966` (fixed in `theme.js`) |
| 2026-06-13 | `uvicorn reload=True` crashed on Python 3.13 / Windows due to WMI bug in reloader subprocess | commit `637e966` (changed to `reload=False`) |
| 2026-06-12 | `settings.html` hardcoded dark-only — no light mode, no toggle | commit `8cd28a4` |
| 2026-06-12 | Heatmap button on dashboard had `hover:bg-indigo-700` instead of `hover:bg-orange-700` | commit `8cd28a4` |
| 2026-06-12 | Latency colour thresholds inconsistent between `index.html` (4 tiers) and `heatmap.html` (5 tiers) | commit `8cd28a4` (standardised to 5 tiers matching `dot-utils.js`) |
| 2026-06-12 | Duplicate `<style>` block in `heatmap.html` (grid styles defined twice) | commit `8cd28a4` |
| 2026-06-12 | `toggleDarkMode()` copy-pasted as 7-line inline function in `index.html` | commit `8cd28a4` (moved to `theme.js` export) |

---

## Design Decisions

### CSV kept alongside SQLite DB
The original project used a flat CSV file as the camera inventory. SQLite was added (June 2026) as the authoritative backing store — typed schema, concurrent write safety, relationships — while keeping the CSV as an import/export format for operator compatibility. On each startup, the CSV is upserted into the DB, so operators can still edit the file directly and restart. `GET /get_csv` regenerates CSV from the DB on demand.

### `location_map` as in-memory cache
All routes read from `state.location_map` (a plain Python dict rebuilt from DB at startup) rather than querying the DB on every request. This keeps request latency negligible and avoids async DB sessions throughout the route layer. The trade-off is that camera edits require a `load_from_db()` call — this is done automatically after every CSV/DB write operation.

### Drivers are stateless singletons
Camera drivers hold no instance state — they are pure HTTP functions. One instance per type is registered at startup in `app/cameras/__init__.py`. This makes them trivially safe to share across concurrent requests and straightforward to test in isolation.

### Panasonic `sync_time` calls `get_info()` internally
The Panasonic driver must detect the camera model (UE150 vs HE130 use different CGI endpoints) before syncing time. Rather than reading the cached `model` field from `location_map` (which may be stale), the driver calls `get_info()` at sync time. This costs one extra round trip per camera but keeps all Panasonic protocol knowledge inside the driver, not in the route or service layer.

### Sony and BMD command encoding
Panasonic commands are raw protocol strings (`ORS:0`, `#APC80008000`). Sony and BMD use HTTP REST or CGI APIs whose calls cannot be encoded as simple strings. The solution: each translator encodes the full HTTP call as a JSON string (`{"method":"PUT","path":"...","body":{...}}`), and the driver's `send_command()` parses and executes it. This keeps the `send_command(ip, command_str)` interface uniform across all driver types.

### 5-tier latency colour system
The dashboard uses five visual tiers for camera ping latency, defined in `static/dot-utils.js` and `static/css/tokens.css`. The thresholds (20/50/100/200 ms) are chosen for cameras on a broadcast LAN where <20 ms is normal and >200 ms indicates a routing problem. All four pages now use the same tiers.
