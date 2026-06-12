# Known Issues & Technical Debt

This document records bugs, design limitations, and deliberate trade-offs.
Update it when issues are fixed or new ones discovered.

---

## Active Issues

### Blocking HTTP inside async routes
**Files:** `app/routes/system.py` (`update_camera_frequency`, `apply_camera_format`),
`app/routes/cameras.py` (`update_name`)
**Problem:** These routes use `requests.get()` / `requests.post()` (synchronous)
directly inside `async def` handlers. This blocks the entire asyncio event loop
for the duration of the HTTP call — typically 2–10 seconds. During that time no
other requests, WebSocket messages, or status polls can proceed.
**Fix:** Wrap with `await asyncio.to_thread(requests.get, ...)` or migrate to
`aiohttp`. `apply_camera_format` is the most critical because it calls multiple
cameras sequentially and has a 20-second sleep.
**Priority:** High — will cause timeouts when many cameras are involved.

### Admin credentials in env / hardcoded default
**File:** `app/routes/auth.py`
**Problem:** Default credentials are `admin / 12345`. The `SECRET_KEY` for
session signing defaults to `"super_secret_key"`. Both are insecure for any
non-local deployment.
**Fix:** Always set `ADMIN_PASSWORD` and `SECRET_KEY` via environment variables
before deploying. A future improvement would be a proper user table in the DB.
**Priority:** Medium — acceptable for closed LAN deployments, not for internet-facing.

### CORS wildcard with credentials
**File:** `main.py`
**Problem:** `allow_origins=["*"]` combined with `allow_credentials=True` is
rejected by browsers (CORS spec prohibits wildcard + credentials). This means
cross-origin requests with cookies will silently fail.
**Fix:** Set `allow_origins` to the actual frontend origin(s).
**Priority:** Low — only matters if the frontend is served from a different origin.

### `status_cache` never written
**File:** `app/services/status.py` (`_poll_camera`)
**Problem:** The per-IP TTL cache in `state.status_cache` is checked on read but
is only written on successful ping (not on failure). A camera that fails
consistently never has its cache entry written, so the TTL check never triggers
and it's always pinged live. This is harmless but wastes one HTTP call per poll cycle.
**Fix:** Write the cache entry on both success and failure.
**Priority:** Low — cosmetic.

### CSV editor sends raw rows (no schema validation)
**File:** `app/routes/inventory.py` (`save_edited_csv`)
**Problem:** The `/edit_csv` POST accepts a list-of-lists and writes them to the
CSV file and DB without validating column counts, IP format, or required fields.
A bad edit can corrupt the inventory.
**Fix:** Add Pydantic validation on the incoming rows before writing.
**Priority:** Medium.

### `apply_camera_format` blocks on frequency domain switch
**File:** `app/routes/system.py`
**Problem:** When a camera needs a frequency domain change before a format change,
the code calls `await asyncio.sleep(20)` and then `requests.get()` (blocking).
The 20-second sleep is correct (cameras reboot) but `requests.get` still blocks.
**Fix:** Migrate to `aiohttp` and run all cameras concurrently instead of
sequentially.
**Priority:** High — takes O(n × 21) seconds for n cameras needing a domain switch.

### LRC integration is not wired into the app
**File:** `routers/lrc_runner.py`, `routers/LRC.py`
**Problem:** The LRC TCP listener exists as standalone code but is never started
as a background task in `main.py`. The `/lrc_route` endpoint exists but the
async LRC listener that would call it is not running.
**Fix:** Start `lrc_runner` as an asyncio background task in the lifespan handler.
Requires LRC host/port to be configured correctly in environment.
**Priority:** Medium — depends on whether LRC integration is needed in production.

---

## Design Decisions (Intentional)

### location_map as runtime cache
The `state.location_map` dict is the primary runtime data structure for camera
access. It is populated from the DB at startup and after any inventory change.
All routes read from it rather than querying the DB on every request. This is
fast but means a DB change only takes effect after `load_from_db()` is called.

### SQLite over PostgreSQL
SQLite was chosen to maintain zero-infrastructure deployment (same as the
original CSV approach). For a deployment with multiple app instances or heavy
concurrent writes, PostgreSQL would be appropriate. SQLModel makes this a
one-line change in `app/db.py`.

### driver.sync_time() calls get_info() internally
The Panasonic driver's `sync_time` calls `get_info()` to detect the model and
choose the correct endpoint. This means every time sync triggers an additional
HTTP call per camera. A future optimisation is to pass the known model as a
parameter, but this would complicate the `CameraDriver` abstract interface.

### cameras/panasonic.py kept at root
The original `cameras/panasonic.py` was the HTTP send layer. The new
`app/cameras/panasonic.py` implements the full `CameraDriver` interface.
The root `cameras/` folder can be removed once `router.py` no longer references it.
**Current state:** `router.py` now uses `app/cameras/` exclusively. The root
`cameras/` folder is dead code and can be deleted.

### No authentication on most endpoints
Only `/login` checks credentials. All other endpoints are unprotected. This is
appropriate for closed LAN use but not for internet exposure.

---

## Resolved Issues

| Date | Issue | Fix |
|------|-------|-----|
| 2026-06 | Dead `lifespan()` definition (first was silently overwritten) | Removed duplicate |
| 2026-06 | `sync_time` skipped all cameras (cache dict vs string comparison) | Fixed `.get("status")` |
| 2026-06 | `time.sleep(20)` blocked asyncio event loop | Changed to `await asyncio.sleep(20)` |
| 2026-06 | `asyncio.create_task` called from sync context in `log_event` | Guarded with `get_running_loop()` |
| 2026-06 | `connected_clients`, `location_lock` defined twice | Removed duplicates |
| 2026-06 | Bare `except:` swallowed `KeyboardInterrupt` on WS paths | Changed to `except Exception:` |
