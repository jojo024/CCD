# Known Issues & Technical Debt

This file tracks known problems, design decisions, and areas for future improvement.
Updated as issues are discovered or resolved. Bugs fixed in the June 2026 rework are in the Resolved section.

---

## Active Issues

### Tailwind CSS loaded from CDN on some pages, local file on others
**Status: Verified resolved** — all pages use the custom `app.css` / `tokens.css` system. No Tailwind CDN references remain. (Issue was from the pre-redesign era.)

### Blackmagic time sync not supported
**File:** `app/cameras/blackmagic.py`
**Severity:** Low (by design)
**Description:** The BMD REST API v1 does not expose a clock-set endpoint. `BlackmagicDriver.sync_time()` always returns `False`. Running `/sync_time` will report BMD cameras as failed.
**Fix:** Verify whether a newer API version or firmware adds a clock endpoint. Alternatively, use NTP at the network level for BMD cameras.

---

## Resolved Active Issues (v1.7.0)

| Date | Issue | Fix |
|---|---|---|
| 2026-06-16 | BMD cameras showed blank name/title on dashboard — `get_info()` populated `model` from `productName` but left `title` empty | `title` now set from `deviceName` field in `/system/product` response |
| 2026-06-16 | No way to reset monitoring statistics — uptime history and incident counts accumulated forever | `DELETE /api/monitoring/events` (admin only) + "Clear Statistics" button on monitoring page |
| 2026-06-16 | Long FQDNs overflowed table cells in all tabs, breaking row alignment | Global `.ip-link` CSS class with `text-overflow:ellipsis; max-width:180px` applied to all IP/hostname cells |
| 2026-06-16 | IPs not consistently clickable across pages | `.ip-link` is an `<a target="_blank">` pointing to `http://{ip}`; applied to dashboard, edit.html, bmd.html, discovery.html, monitoring.html |
| 2026-06-16 | Default browser scrollbar visually inconsistent with dark/light theme | Custom `::-webkit-scrollbar` (6px, surface-2 track, border thumb) added to `app.css`; Firefox `scrollbar-width:thin` fallback |
| 2026-06-16 | Panasonic error table and event timeline shown side-by-side in narrow columns | Moved to full-width stacked cards; current camera status and worst uptime remain side-by-side at fixed 380px height with independent scroll |
| 2026-06-16 | Fleet counter chips showed raw counts with no camera-type breakdown | Hover `title` tooltip computed from cached status, e.g. `"panasonic: 120, sony: 2, blackmagic: 1"` |
| 2026-06-16 | Camera error banner text-only with link to monitoring — required page navigation to see details | "Details" button opens inline modal with full error table (number, IP, location, code, description) |
| 2026-06-16 | No warning when BMD camera nears full drive while recording | `get_recording_status(ip)` polls drive space; stored in `camera_status_cache`; dashboard banner and modal show warning when `drive_used_pct > 80` and recording |
| 2026-06-16 | Scene settings showed 2 hardcoded cards (Day / IR Night); no in-page parameter editor; only 2 of 3 UE150 scene files accessible | Full rewrite: 3 scene cards, editable names, inline parameter editor with dropdowns, per-scene save/reset, configs persisted to `AppSetting` |
| 2026-06-16 | Panasonic `#RER` error polled every 10 s for all cameras — unnecessary network load | Poll TTL raised to 300 s; max 3 cameras per cycle sorted oldest-first |
| 2026-06-16 | Panasonic error code 31 labelled "CAM Life-monitoring Error" — correct label is "Fan 1 Error" | `_RER_ERRORS["31"]` corrected; surrounding entries 27–32 verified against SDK |
| 2026-06-16 | User management showed no page-access chips for admin users, making access state ambiguous | Admin chips now rendered dimmed/disabled to show unrestricted access |
| 2026-06-16 | Monitoring page caused horizontal scrollbar; camera status cards overlapped cards below | Fixed-height cards (380px) with flex scroll; `max-width` override removed; `overflow-x:hidden` on body |

---

## Resolved Active Issues (v1.6.0)

| Date | Issue | Fix |
|---|---|---|
| 2026-06-15 | Sony FR7 all cameras returning 403 on every request — nginx does a case-sensitive `Referer` vs `Host` comparison; `requests` lowercases the URL hostname automatically but our manually-set `Referer` header kept the mixed-case hostname from the DB (e.g. `Cat.camera…` vs `cat.camera…`), so nginx blocked the request before auth was evaluated | Use `ip.lower()` in the `Referer` header in `_make_session()` and `_make_preemptive_session()` |
| 2026-06-15 | Sony FR7 auth method using `PreemptiveDigestAuth` with hardcoded `realm="Sony"` and static nonce — fails on cameras whose firmware uses a different realm, returns 403 | Switched to `requests.auth.HTTPDigestAuth` (standard challenge-response gets real realm/nonce from camera's 401); `PreemptiveDigestAuth` kept as fallback for firmware that closes the connection before sending a 401 |
| 2026-06-15 | Sony FR7 Digest auth silently skipped — `requests` challenge-response sends unauthenticated first request; some FR7 firmware closes the TCP connection instead of responding with a 401, so the auth exchange never completes | `PreemptiveDigestAuth` fallback in `_request()` retries with a precomputed `Authorization` header when a `ConnectionError` is caught on the first attempt |
| 2026-06-15 | Sony FR7 returning 401 despite correct credentials — camera requires a browser-style `User-Agent` and a `Referer` header matching the request hostname | Added `Mozilla/5.0` User-Agent and `Referer: http://{ip.lower()}/` to all Sony sessions in `_make_session()` |
| 2026-06-15 | Sony `get_info` diagnostic lines (HTTP status, auth mode, response) only visible in server log, not dashboard | Changed from `logger.info()` to `log_event()` so lines broadcast to `/ws/logs` and appear in the dashboard log panel |
| 2026-06-15 | CSV import had no choice between overwrite-all and upsert — always silently upserted | Import dialog added to `edit.html`; **Update / append** upserts by IP, **Replace all** deletes then re-inserts; backend `?replace=true` param |
| 2026-06-15 | CSV missing Username/Password columns — credentials set in Settings were lost when exporting and re-importing CSV | `Username` and `Password` columns added to CSV export/import; on upsert, existing credentials are preserved when columns are blank |
| 2026-06-15 | CSV had duplicate IP column (`IP` empty, `URL`, `CAM SERVER config` all holding the same hostname) | New format: `CAM NUMBER, IP, Cam Type, LOCATION, Colour, Status, Name, Username, Password`; import still accepts old `URL` column as fallback |
| 2026-06-15 | Renumber button reassigned numbers in DB insertion order (1, 10, 11, 101…) instead of numeric ascending | Button removed; numbers are edited directly per row; table sorts numerically by # column header click |
| 2026-06-14 | BMD page showed "Select a camera from the list" indefinitely — control panel only appeared after a manual click | Auto-select first camera at end of `loadCameraList()` in `bmd.html` |
| 2026-06-14 | Model/version info blank on all pages until dashboard was loaded at least once | `asyncio.create_task(update_models())` added to lifespan after `load_from_db()` — model info fetched at startup |
| 2026-06-14 | Monitoring "Most used cameras" always empty without TSL tally configured, making page look broken | Replaced with "Current camera status" table using `/locations` + `/camera_status` — always populated by camera polling loop |
| 2026-06-14 | BMD drive remaining always showed "—" — `get_full_state` and `get_extended_info` looked for `slot.activeDisk.remainingRecordTime.totalSeconds`; BMD REST API v1 exposes `slot.recordingTimeAvailable` (seconds, direct field) | Changed both workingset parsing blocks to `slot.get("recordingTimeAvailable")`; also added `if not slot: continue` guard in `get_extended_info` to match `get_full_state` |
| 2026-06-14 | BMD firmware version showed codec+framerate string instead of actual version — `get_info()` called `/system/format` | Changed to call `/system/product` which returns `softwareVersion` (e.g. `"9.6.2"`), `productName`, `deviceName`; also corrected doc comment for `/system` endpoint |
| 2026-06-14 | Sony FR7 model and version always blank despite correct field names — `inquiry.cgi` response is `&`-delimited but parser split on `\n` | Replaced `text.splitlines()` with `text.replace("&", "\n").splitlines()`; added per-request `WARNING` logging (status code + response snippet) to surface auth failures |
| 2026-06-14 | Secondary pages (Snapshots, Discovery, Monitoring, BMD) body and nav bar permanently invisible when `type="module"` script errored | Replaced JS-gated `body { opacity: 0 } → body.ready { opacity: 1 }` with pure CSS `@keyframes page-fadein`; removed `body.classList.add("ready")` from `theme.js` |
| 2026-06-14 | Browser tab favicon missing on 9 of 11 pages | Added `<link rel="icon" href="/static/AW-UE70.png">` to all pages except `index.html` and `login.html` which already had it |

---

## Resolved Active Issues (v1.5.0)

| Date | Issue | Fix |
|---|---|---|
| 2026-06-14 | All BMD cameras shared a single `BMD_API_TOKEN` env var — no per-device token management | `auth_token` column added to `Camera` table; `_migrate()` adds it to existing DBs; Settings editor shows token field for BMD cameras |
| 2026-06-14 | Sony FR7 cameras had no credential storage — could not use Digest auth for full info or time sync | `username` and `password` columns added to `Camera` table; `SonyDriver` looks up per-camera credentials from `location_map` |
| 2026-06-14 | "Settings" nav link pointed to Panasonic PTZ page, "Edit CSV" pointed to camera inventory — naming misled users about scope | "Settings" → "Panasonic PTZ", "Edit CSV"/"Inventory" → "Settings" across all 10 HTML pages |
| 2026-06-14 | Dashboard polled `/api/routing/tally` every 3 seconds even when no routing protocol was configured | `fetchTally()`, `applyTally()`, tally CSS rules, and Routing nav link removed from `index.html` and all nav menus |
| 2026-06-14 | BMD lens/iris/zoom sliders did not work — `onChange` closure serialised with `.toString()` left `ip` undefined in inline handlers | `sliderRow()` signature changed to take explicit `path` and `bodyKey` string params; handlers use `window._bmdIP` instead of closure variable |

---

## Resolved Active Issues (v1.4.0)

| Date | Issue | Fix |
|---|---|---|
| 2026-06-14 | BMD camera cards showed broken/missing icon — `get_info()` returns `"Blackmagic Studio Camera"` which has no matching PNG | Added `_typeIcon` map `{ blackmagic: 'BMD-MICRO-4K-G2', sony: 'FR7' }` to `index.html`; icon resolved from camera type, not model string |
| 2026-06-14 | Status dots stayed gray on page load — WebSocket first message arrived before `loadLocations()` built the DOM | Fetch `/camera_status` immediately after `loadLocations()` resolves and apply colours synchronously; eliminates the race |
| 2026-06-14 | Fleet count chips showed wrong totals on delta WS broadcasts (1-camera deltas set total=1) | `fleetTotal` set once in `loadLocations()`; `clientStatusCache` accumulates all WS deltas; online count derived from full cache |
| 2026-06-14 | Monitoring/Snapshots/BMD/Discovery pages stuck on "Loading…" — init functions called before `nav.js` loaded so `authedFetch` was undefined | Wrapped all init calls in `window.addEventListener('DOMContentLoaded', …)` — fires after nav.js executes |
| 2026-06-14 | BMD dashboard subtitle blank — `BlackmagicDriver.get_info()` returned empty `version` string | `version` now returns codec + framerate string (e.g. `"BRAW 25fps"`) from `/system` and `/video` endpoints |

---

## Resolved Active Issues (v1.3.0)

| Date | Issue | Fix |
|---|---|---|
| 2026-06-14 | All API endpoints accessible without login — no session enforcement on routes | `require_auth` FastAPI dependency applied at router level in `main.py`; browsers redirect to `/login`, API callers get 401 JSON |
| 2026-06-14 | CORS `allow_origins=["*"]` allowed any origin to make credentialed requests | Replaced with `ALLOWED_ORIGINS` env var (default: `http://localhost:5000`); documented in `.env.example` |
| 2026-06-14 | WebSocket broadcast serialised clients — 50 dashboards waited sequentially | Replaced `for ws in clients` loop with `asyncio.gather()` in `broadcast_log()` and `broadcast_status()` |
| 2026-06-14 | `no such column: camera.maintenance` on databases created before v1.2.0 | `init_db()` now runs `_migrate()`: checks `PRAGMA table_info` and issues `ALTER TABLE ADD COLUMN` for any missing columns; safe to run repeatedly |
| 2026-06-14 | `TypeError: require_auth() missing 1 required positional argument: 'request'` on WebSocket routes | Changed type hint from `Request` to `HTTPConnection` (Starlette base class shared by `Request` and `WebSocket`) |
| 2026-06-14 | `.env` file values ignored — `os.getenv()` does not read `.env` without python-dotenv | Added `python-dotenv` to `requirements.txt`; `load_dotenv()` called before lifespan in `main.py` |
| 2026-06-14 | Status polling fired all 150 cameras simultaneously causing switch queue spikes | Staggered to batches of 15 with 0.5 s between batches in `async_camera_status()` |
| 2026-06-14 | `update_camera_frequency()` processed cameras sequentially (50 × 5 s = 250 s) | Replaced sequential loop with `asyncio.gather()` — all switches run in parallel (~5 s total) |
| 2026-06-14 | No logged-in user shown on nav across pages; login used `prompt()` dialogs | Added `GET /api/me`, `static/nav.js`, `static/login.html`; all 9 pages updated; removed `prompt()` flow from `index.html` |
| 2026-06-14 | Emoji moon/sun icons in theme toggle buttons and scene cards | Replaced with "Light"/"Dark" text labels in `theme.js`; "DAY"/"IR" text in `scene_settings.html` |
| 2026-06-14 | `ccd.db-shm` and `ccd.db-wal` SQLite WAL sidecar files tracked in git | Added to `.gitignore`; removed from tracking with `git rm --cached` |
| 2026-06-14 | Monitoring, Snapshots, Discovery pages silently showed blank content on 401 | Added `authedFetch()` to `nav.js`; all three pages now redirect to `/login?next=<path>` on 401 instead of swallowing the error |
| 2026-06-14 | `UnicodeEncodeError` on Windows cp1252 console for startup banner box-drawing characters | `app/log.py` wraps `sys.stderr.buffer` in a UTF-8 `TextIOWrapper` at import time; `RotatingFileHandler` also set to `encoding='utf-8'` |
| 2026-06-14 | Typo in credential error message: "set py=true" instead of "set DEV_MODE=true" | Fixed in `main.py` lifespan `RuntimeError` message |
| 2026-06-14 | BMD cameras had no dedicated control UI — only recording toggle and extended lens data | Full BMD control panel added at `/bmd`; 30+ REST endpoints covering lens, exposure, color correction, transport, presets |

---

## Resolved Active Issues (v1.2.0)

| Date | Issue | Fix |
|---|---|---|
| 2026-06-14 | Blocking `requests` calls in async handlers (`apply_camera_format`, `update_camera_frequency`, `update_name`) froze event loop | commit pending (wrapped in `asyncio.to_thread()`) |
| 2026-06-14 | `sync_time` iterated cameras sequentially (7.5 min for 150 cameras) | commit pending (converted to `asyncio.gather()`) |
| 2026-06-14 | Default credentials not enforced on startup | commit pending (`RuntimeError` in lifespan, bypassed by `DEV_MODE=true`) |
| 2026-06-14 | No Docker health check or `/health` endpoint | commit pending (added `GET /health`, `healthcheck:` in docker-compose.yml) |
| 2026-06-14 | SQLite in default journal mode blocking concurrent reads | commit pending (`PRAGMA journal_mode=WAL` in db.py) |

---

## Previously Active Issues (resolved earlier)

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
