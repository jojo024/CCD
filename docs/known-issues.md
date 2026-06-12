# Known Issues & Technical Debt

This file tracks known problems, design decisions that were made under constraint,
and areas that need improvement. Updated as issues are discovered or resolved.

---

## Active Issues

### `apply_camera_format` blocks the event loop
**File:** `app/routes/system.py`
**Severity:** Medium
**Description:** The `apply_camera_format` endpoint uses `requests.get()` (synchronous/blocking)
inside an `async` function. For large camera counts, this blocks the entire FastAPI event loop
while waiting for each camera to respond.
**Fix:** Replace `requests.get()` calls with `asyncio.to_thread(requests.get, ...)` or migrate
to `aiohttp`. Same applies to `update_camera_frequency`.
**Workaround:** Only run format changes during maintenance windows when WebSocket latency
spikes are acceptable.

### `update_name` and `update_camera_frequency` also block event loop
**File:** `app/routes/cameras.py`, `app/routes/system.py`
**Severity:** Low-Medium
**Description:** Same blocking `requests.get()` pattern as above.
**Fix:** Same — wrap in `asyncio.to_thread()`.

### Admin credentials in `.env` not enforced
**File:** `app/routes/auth.py`, `.env.example`
**Severity:** Medium
**Description:** Default credentials are `admin:12345` via env vars. If `.env` is not
configured before deployment, the defaults remain active.
**Fix:** Add a startup check that refuses to start if default credentials are detected
in non-development environments. Consider hashing the password at rest.

### Session secret key defaults to hardcoded string
**File:** `main.py`
**Severity:** Medium
**Description:** `SECRET_KEY` env var defaults to `"super_secret_key"` if not set.
Any deployment without a proper `.env` is insecure.
**Fix:** Raise an error on startup if `SECRET_KEY` is set to the default value
(same as the credentials check above).

### `sync_time` blocks per-camera in a loop (not concurrent)
**File:** `app/routes/system.py`
**Severity:** Low
**Description:** The sync_time route iterates cameras sequentially. For 100+ cameras,
this takes minutes if each camera has a 3-second timeout.
**Fix:** Use `asyncio.gather()` to run all `driver.sync_time()` calls concurrently,
same pattern as the status polling loop.

### LRC columns missing from current CSV
**File:** `routers/LRC.py`
**Severity:** Low
**Description:** `LRC.py` reads `SDNO_DESTINATION_ID`, `ROUTER ID`, `CONTROLLER`, `CAMERA`
columns from the CSV. These columns do not exist in the current `CameraSetup.csv`, so
the LRC module silently loads an empty mapping. LRC routing will not function until
the CSV is extended with these columns.
**Fix:** When LRC is needed, add the columns to the CSV and re-import into DB.
Long-term: add `lrc_destination_id` and `lrc_source_id` columns to the Camera DB model
(already defined, just unpopulated).

### Camera `name` field empty for all current cameras
**File:** `app/db_models.py`, `CameraSetup.csv`
**Severity:** Low
**Description:** The `NAME` column in the CSV is blank for all 187 cameras.
The dashboard falls back to showing `CAM NUMBER` instead, which works but is not descriptive.
**Fix:** Populate the NAME column in the CSV. After re-upload, names will appear
in the dashboard and logs.

---

## Resolved Issues

| Date | Issue | Fix commit |
|---|---|---|
| 2026-06-12 | Double `lifespan()` definition — first one was dead code | `8f1b7a4` |
| 2026-06-12 | `sync_time` compared status dict to string `"online"` | `8f1b7a4` |
| 2026-06-12 | `time.sleep(20)` blocking async event loop in format change | `8f1b7a4` |
| 2026-06-12 | `asyncio.create_task()` called from sync `log_event` | `8f1b7a4` |
| 2026-06-12 | `connected_clients` and `location_lock` defined twice | `8f1b7a4` |
| 2026-06-12 | Bare `except:` swallowing all exceptions including KeyboardInterrupt | `8f1b7a4` |

---

## Design Decisions

### CSV kept alongside SQLite DB
The original project used a flat CSV file as the camera inventory. SQLite was added as
the authoritative backing store (typed schema, concurrent writes, relationships) while
keeping the CSV as an import/export format for compatibility with existing workflows.
On each startup, the CSV is upserted into the DB, so operators can still edit the file
directly and restart the service.

### `location_map` kept as in-memory cache
Rather than querying the DB on every request, all routes read from `state.location_map`
(a plain Python dict rebuilt from the DB at startup). This keeps request latency low
and avoids the complexity of async DB sessions throughout the route layer.
The trade-off: camera edits require a reload of `location_map` (done automatically by
the inventory service after any CSV/DB write).

### Drivers are stateless singletons
Camera drivers hold no state — they are pure functions over HTTP. A single instance
per type is registered at startup (`app/cameras/__init__.py`). This avoids per-request
instantiation overhead and keeps the driver interface easy to test.

### Panasonic `sync_time` calls `get_info()` to detect model
The Panasonic driver calls `get_info()` inside `sync_time()` to determine which endpoint
to use (AW-UE150 vs AW-HE130 use different CGI paths). This makes `sync_time` slightly
slower (two round trips per camera) but keeps all Panasonic protocol knowledge inside
the driver rather than in the route or service layer.
