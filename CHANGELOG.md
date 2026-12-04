# Changelog

---

## [Unreleased]

### Changed
- **Camera inventory no longer committed or bundled** (`CameraSetup.csv`, `app/config.py`, `app/services/inventory.py`, `.github/workflows/release.yml`): the real site inventory is removed from the repository and git-ignored, and release binaries no longer bundle it. `CameraSetup.example.csv` shows the format. A `CameraSetup.csv` placed next to the executable (or in the project root from source) still seeds an empty database on first run; without one, CCD starts with an empty inventory and logs how to add cameras instead of a CSV import error. Existing installs are unaffected: their database already holds the cameras.

## [v1.9.0] — 2026-06-20

### Added
- **Self-update system** (`app/version.py`, `app/services/updater.py`, `app/routes/update.py`): Release builds can update themselves directly from the web UI without any external tooling. The running version is injected at build time via a bundled `VERSION` file (written by CI from the git tag). A background task checks GitHub Releases every 24 h; the result is cached in memory and surfaced via `GET /api/version`. `POST /api/update/apply` (admin only) downloads the matching platform binary (`ccd-linux-amd64` / `ccd-windows-amd64.exe`), verifies its SHA-256 checksum against the release `checksums.txt`, writes the new binary to disk, and schedules an atomic swap + process relaunch 1.5 s after the HTTP response flushes. Linux uses rename-then-exec (the running inode stays open); Windows drops a self-deleting `.bat` via `DETACHED_PROCESS` since the live `.exe` is locked.
- **Update UI in settings page** (`static/settings.html`): New "About / Updates" card at `#updates` shows the running version, a "Check for updates" button (any logged-in user), and an "Apply update" button (admin, packaged builds only). After clicking Apply the page polls `GET /api/health` every 2 s until the new version is reported, then reloads automatically.
- **Per-page update badge** (`static/nav.js`): When an update is available, every page's nav bar shows a small `"↑ update"` badge linking to the settings update card.
- **`GET /api/health`** (`app/routes/update.py`): Unauthenticated health probe that includes the running `version` string — used by the frontend restart-detection loop and available for external monitors.
- **GitHub Actions release binaries** (`.github/workflows/release.yml`): Release workflow now builds standalone PyInstaller `--onefile` executables for Linux amd64 and Windows amd64, verifies each with a SHA-256 checksum, and uploads both binaries plus a combined `checksums.txt` to the GitHub Release. Previously only release notes were generated with no build artifacts.
- **PyInstaller frozen-path support** (`app/config.py`): When running as a PyInstaller bundle, `STATIC_DIR` and `CSV_FILE` resolve from `sys._MEIPASS` (read-only bundle extraction dir) while `ccd.db`, `logs/`, and `snapshots/` resolve from the executable's directory so they persist across restarts.

### Changed
- **`POST /api/update/check`** returns `self_update_supported: false` in dev and Docker so the UI can show an explanatory note instead of a non-functional Apply button.
- **First-run bootstrap for packaged builds** (`main.py`): When the binary runs for the first time with no `.env` alongside it, CCD now auto-generates a secure random `ADMIN_PASSWORD` and `SECRET_KEY`, writes them to `.env` next to the executable, and prints the generated admin password to stdout. Previously the app crashed immediately with "Default credentials detected". `load_dotenv()` is now passed the exe-directory path explicitly so it works regardless of the user's working directory.
- **PyInstaller hidden imports** (`.github/workflows/release.yml`): Added `--collect-all websockets` (uvicorn WebSocket implementation) and `--hidden-import=sqlalchemy.dialects.sqlite` to prevent runtime import failures on platforms where PyInstaller's static analysis misses dynamically loaded modules.

---

## [v1.8.0] — 2026-06-16

### Added
- **Tally breathing indicator on dashboard** (`static/index.html`, `app/services/status.py`): A small dot overlaid on the camera icon pulses red (PGM) or green (PVW) when the camera is live on tally. `tally_pgm` / `tally_pvw` booleans added to the WebSocket status broadcast from `state.tally_state`, updated every 10s. No extra poll — derived from the existing TSL/SW-P08/Ember+ tally state. Requires TSL UMD or a routing protocol configured under `/routing`.
- **Camera usage tracking in monitoring** (`static/monitoring.html`, `app/routes/monitoring.py`): "Most used cameras — PGM tally time" table restored to the monitoring page, ranked by accumulated PGM tally time over a user-selectable period (24h / 7d / 30d). Shows PGM time, PGM cut count, and PVW time per camera.
- **Usage CSV export** (`app/routes/monitoring.py`): `GET /api/monitoring/usage.csv?period=...` downloads all tally usage data as a spreadsheet. "Download CSV" button on the monitoring page triggers it.
- **Technitium Test + Sync** (`app/services/technitium.py`, `app/routes/discovery.py`, `static/discovery.html`): "Test Technitium" button pings the configured server (`POST /api/discovery/technitium/test`) and reports success/error inline. "Sync Cameras to DNS" (`POST /api/discovery/technitium/sync`) creates A records for all cameras with a non-IP name field and shows a synced/skipped/failed count.

### Fixed
- **WebSocket heartbeat dot missing on non-dashboard pages** (`static/ws.js`, `static/nav.js`, `static/settings.html`): The nav-brand animated dot (connected / stale / disconnected) was only active on pages that explicitly imported `ws.js`. `nav.js` now auto-starts the heartbeat via a dynamic import after page load, skipping it if the page already called `connectStatusWS()`. `settings.html` was using a bare `new WebSocket` with no ping/pong or stale detection; replaced with the proper `ws.js` import.

---

## [v1.7.0] — 2026-06-16

### Added
- **Scene settings rewrite** (`static/scene_settings.html`, `app/routes/scenes.py`): 3 scene cards replacing the old 2-card Day/IR layout. Each card shows a live parameter summary and has an Edit button that expands an inline panel with dropdowns for Iris Mode, Shutter, Gain, ND Filter, WB Mode, Colour Temp, Gamma, Detail, DRS, DNR, and Day/Night. Scene names are user-editable. `GET /api/scene_config` returns all 3 configs; `PUT /api/scene_config/{n}` persists them to `AppSetting` as JSON. `PUT` with `{reset: true}` restores defaults. All 3 UE150 scene files (XSF:1/2/3) are accessible.
- **BMD drive warning** (`app/cameras/blackmagic.py`, `app/services/status.py`, `static/index.html`): `BlackmagicDriver.get_recording_status(ip)` — lightweight method polling `/transports/0/record` and `/media/workingset`. Polled every 60 s for online BMD cameras (2 per cycle, oldest-first); `bmd_recording` and `bmd_drive_used_pct` stored in `camera_status_cache` and broadcast via WebSocket. Dashboard error banner and modal warn when drive is over 80% full while recording.
- **Camera error detail modal** (`static/index.html`): Dashboard error banner gains a "Details" button opening an inline modal with a full per-camera table (number, IP, location, error code, description) for both Panasonic errors and BMD drive warnings. Backdrop click closes the modal.
- **Monitoring stats flush** (`app/routes/monitoring.py`, `static/monitoring.html`): `DELETE /api/monitoring/events` (admin-only) deletes all `CameraEvent` rows. "Clear Statistics" button appears for admins in the period selector row with a confirmation dialog.

### Changed
- **Monitoring layout** (`static/monitoring.html`, `static/css/app.css`): Current camera status and worst uptime cameras are side-by-side at a fixed height of 380 px with independent scroll — no longer overflow into cards below. Panasonic error status and event timeline moved to full-width stacked cards (one below the other) for better readability. `max-width:1200px` inline override removed; page now uses the standard 1400 px `.ccd-page` width. `overflow-x:hidden` added to `body` in `app.css` to prevent horizontal scrollbar site-wide.
- **Panasonic `#RER` error polling** (`app/services/status.py`): Poll TTL raised from 60 s to 300 s; at most 3 cameras polled per 10-second cycle; eligible cameras sorted oldest-polled-first to spread load evenly across cycles.
- **BMD `get_info()` title** (`app/cameras/blackmagic.py`): `title` field now populated from `deviceName` (user-configured camera name set on the BMD web UI), consistent with Panasonic TITLE and Sony CameraName. Previously always empty.
- **User management page** (`static/users.html`): Page-access chips now rendered for admin users (dimmed and disabled) to make it visually clear that admin role grants unrestricted page access. Previously admin rows showed no chips.

### Fixed
- **Panasonic error code 31** (`app/cameras/panasonic.py`): Corrected from "CAM Life-monitoring Error" to "Fan 1 Error". SDK error table entries 27–32 verified and corrected.
- **IP links global** (`static/css/app.css`, `static/index.html`, `static/edit.html`, `static/bmd.html`, `static/discovery.html`, `static/monitoring.html`): `.ip-link` class applied consistently across all pages — monospace, accent colour, `text-overflow:ellipsis`, `max-width:180px`, opens camera web UI in new tab.
- **Custom scrollbar theme** (`static/css/app.css`): `::-webkit-scrollbar` (6 px, surface-2 track, border-colour thumb) and Firefox `scrollbar-width:thin` added globally to match the dark/light theme.
- **Fleet stat chip tooltips** (`static/index.html`, `static/monitoring.html`): Hover `title` attribute on each chip shows camera-type breakdown, e.g. `panasonic: 120, sony: 2, blackmagic: 1`.

---

## [v1.6.0] — 2026-06-15

### Added
- **Startup model/version fetch** (`main.py`): `update_models()` now runs as a background task immediately after `load_from_db()` in the server lifespan. Model name, codec/framerate (BMD), and firmware strings (Panasonic/Sony) are populated before the first user visits any page. Previously, model info was only fetched when someone first loaded the dashboard — every other page and first-load had blank subtitles.
- **CSV import mode dialog** (`static/edit.html`): The "Import CSV" button now shows a dialog before uploading, offering **Update / append** (upsert by IP — updates existing cameras, adds new ones, preserves credentials not in the CSV) or **Replace all** (wipes the entire camera table and rebuilds from the CSV). Previously import silently upserted with no user control over behaviour. Backend honours `?replace=true` query param on `POST /upload_csv`.
- **Username/Password columns in CSV** (`app/services/inventory.py`, `app/routes/inventory.py`, `CameraSetup.csv`): Exported CSV now includes `Username` and `Password` columns so credentials survive round-trips (export → edit → re-import). On upsert, existing credentials are preserved when the CSV leaves those columns blank. Backward-compatible: the old `URL` column is still accepted as a fallback for the IP address.

### Changed
- **CSV column format simplified** (`app/services/inventory.py`, `CameraSetup.csv`): Legacy format had the camera IP/hostname in three columns (`IP` empty, `URL`, `CAM SERVER config`). New format: `CAM NUMBER, IP, Cam Type, LOCATION, Colour, Status, Name, Username, Password` — one IP column, no redundant duplicates. Import code accepts both the new `IP` column and the old `URL` column for backward compatibility.
- **Renumber button removed from Settings** (`static/edit.html`): The "Renumber" toolbar button assigned sequential numbers 1, 2, 3… but iterated in DB insertion order, producing non-intuitive results (1, 10, 11, 101…). Removed per issue #24. The # column header remains clickable for in-table sorting. Camera numbers can be edited directly per row.
- **Monitoring — Current camera status table** (`static/monitoring.html`): "Most used cameras — by PGM tally time" replaced with a real-time "Current camera status" table. Sorted online-first then by latency ascending; shows camera number, IP, location, online/offline status, latency, and model/version. Populates immediately on page load with no event history or tally integration required. The previous table was always empty without TSL UMD configured.
- **BMD control panel auto-select** (`static/bmd.html`): First camera in the sidebar is auto-selected when the page loads. The control panel renders immediately without requiring the user to click a camera. Previously the page showed "Select a camera from the list" indefinitely.

### Fixed
- **Sony FR7 Digest auth silently failing** (`app/cameras/sony.py`): The standard `requests` Digest auth flow sends an unauthenticated request first, waits for a 401 with a WWW-Authenticate challenge, then resends with credentials. Sony FR7 closes the connection on the first (unauthenticated) request rather than issuing a 401 — so credentials were never sent. Fixed with a `PreemptiveDigestAuth` class that computes and injects the `Authorization: Digest` header on the first request using a fixed nonce that Sony accepts.
- **Sony FR7 returning 401 despite valid credentials** (`app/cameras/sony.py`): Sony FR7 rejects requests without a browser-style `User-Agent` header. Added `Mozilla/5.0 (Windows NT 10.0; Win64; x64)` as the User-Agent and `Referer: http://{ip}/` to all Sony session headers. Both are required for the camera to accept the connection.
- **Sony FR7 `get_info` log lines not visible on dashboard** (`app/cameras/sony.py`): Diagnostic lines (HTTP status, response snippet, auth mode) from `get_info()` used `logger.info()` which only goes to the server log file. Changed to `log_event()` so they broadcast to the `/ws/logs` stream and appear in the dashboard log panel.
- **BMD firmware version** (`app/cameras/blackmagic.py`): `get_info()` now calls `GET /system/product` which returns `{"softwareVersion": "9.6.2", "productName": "Micro Studio Camera 4K G2", "deviceName": "..."}`. Previously called `/system/format` (codec+framerate) and surfaced that as the version string. Dashboard now shows the actual firmware version and correct product name.
- **Sony FR7 model and version always blank** (`app/cameras/sony.py`): `inquiry.cgi` responses use `&` as delimiter (query-string style — e.g. `LanguageInfo=english&ModelName=ILME-FR7&SoftVersion=4.00&...`). The parser split on newlines, so the entire response was treated as one line and only `LanguageInfo` was parsed; `ModelName` and `SoftVersion` were silently dropped. Fixed by replacing `&` with `\n` before splitting.
- **BMD drive remaining always blank** (`app/cameras/blackmagic.py`): Both `get_full_state()` and `get_extended_info()` looked for `slot.activeDisk.remainingRecordTime.totalSeconds`; BMD REST API v1 exposes `recordingTimeAvailable` as a direct integer field on each workingset slot (seconds available at current format). Changed both parsing blocks to use `slot.get("recordingTimeAvailable")`. Also added `if not slot: continue` guard in `get_extended_info()` to handle null slots consistently with `get_full_state()`.
- **Secondary pages blank / nav bar invisible** (`static/css/app.css`, `static/theme.js`): `body { opacity: 0 }` required a JS module to call `body.classList.add("ready")` for the page to become visible. If the module script failed for any reason (missing export, network error) the body stayed permanently invisible including the nav bar. Replaced with a pure CSS `@keyframes page-fadein` animation — no JS dependency.
- **Favicon missing on 9 pages**: Only `index.html` and `login.html` had the browser-tab icon. Added `<link rel="icon" href="/static/AW-UE70.png">` to all remaining HTML pages.

---

## [v1.5.0] — 2026-06-14

### Added
- **Per-camera credentials** (`app/db_models.py`, `app/db.py`, `app/services/inventory.py`): `auth_token`, `username`, and `password` fields added to the `Camera` SQLModel table. `_migrate()` in `app/db.py` adds these columns to existing databases automatically via `ALTER TABLE` — no manual migration needed.
- **Type-aware auth editor in Settings** (`static/edit.html`): Auth column in the inventory editor (`/edit_csv`) shows a Bearer token field for BMD cameras, or username + password fields for Panasonic/Sony cameras. The displayed fields switch dynamically when the camera type selector changes in an edit or add row.
- **Sony per-camera Digest credentials** (`app/cameras/sony.py`): `SonyDriver.get_info()` and `sync_time()` look up `username`/`password` from `location_map` via `_get_credentials(ip)`, falling back to empty string (unauthenticated) if not set. Previously Sony cameras could only operate without auth.

### Changed
- **Nav bar rename — Panasonic PTZ / Settings** (all 10 HTML pages): `<a href="/camera_settings">` renamed from "Settings" to "Panasonic PTZ". `<a href="/edit_csv">` renamed from "Edit CSV"/"Inventory" to "Settings". `<title>` of `edit.html` updated to "CCD — Settings". The old "Settings" label was misleading because that page is Panasonic-specific (format, time sync, scenes).
- **Routing tally overlay removed from dashboard** (`static/index.html`): `fetchTally()`, `applyTally()`, `_tallyData`, the 3-second polling setInterval, and `.tally-pgm` / `.tally-pvw` / `.tally-pip` CSS rules removed. The polling ran every 3 seconds against `/api/routing/tally` even when no routing protocol is configured. The Routing nav link also removed from all pages. Backend routing stack (SW-P08, Ember+, TSL UMD) remains fully implemented — see Future items for re-activation instructions.

### Notes
- **BMD without auth**: BMD REST API already worked without bearer token — `_auth_headers(ip)` returns `{}` when no token is set, and cameras with access control disabled respond 200 to all requests. No code change was needed; this is existing behaviour surfaced in testing.

---

## [v1.4.0] — 2026-06-14

### Fixed
- **BMD/Sony camera icons missing** (`static/index.html`): Dashboard was building icon path as `/static/${cam.model}.png`. BMD cameras return `"Blackmagic Studio Camera"` from `get_info()` and Sony returns `"ILME-FR7"` — neither had a matching PNG. Added `_typeIcon` map `{ blackmagic: 'BMD-MICRO-4K-G2', sony: 'FR7' }` so non-Panasonic types resolve the icon from camera type rather than the model string.
- **Status dots gray after page load** (`static/index.html`): Race condition between the WebSocket first-message snapshot and DOM construction — if the WS message arrived before `loadLocations()` built the camera rows, `querySelectorAll("[data-key]")` found nothing and dots stayed unstyled. Fixed by calling `fetch('/camera_status')` immediately after `loadLocations()` resolves and stamping colours synchronously. Deterministic post-render apply, no timing dependency.
- **Fleet count fluctuating on delta WS messages** (`static/index.html`): `updateCameraStatus(data)` was using `Object.keys(data).length` as `total`. Delta broadcasts carry only 1–2 changed cameras, so `total` jumped to 1 after the first poll cycle. Fixed: `fleetTotal` is set once inside `loadLocations()`; `clientStatusCache` accumulates all WS updates so online count is always derived from the full fleet.
- **Monitoring/Snapshots/BMD/Discovery blank on page load** (`static/monitoring.html`, `static/snapshots.html`, `static/bmd.html`, `static/discovery.html`): Init functions (`loadAll`, `loadCameraList`, etc.) were called at the bottom of the inline `<script>` block, before `<script src="/static/nav.js">` had executed. `authedFetch` was `undefined`, causing TypeErrors that left all "Loading…" placeholders in place. Wrapped all init calls in `window.addEventListener('DOMContentLoaded', …)` — fires after all classic scripts (including nav.js) have executed.

### Added
- **BMD version string on dashboard** (`app/cameras/blackmagic.py`): `BlackmagicDriver.get_info()` now returns `version=fmt` where `fmt` is the codec + framerate string (e.g. `"BRAW 25fps"`, `"H.264 30fps"`). Displayed as a subtitle below the camera number on each BMD card. BMD REST API v1 does not expose firmware version — codec+framerate is the most useful runtime info available from `/system` and `/video`.

---

## [v1.3.0] — 2026-06-14

### Added
- **`GET /api/me`** — public endpoint returning `{"user":"<username>"}` or `{"user":null}`; used by the new shared nav widget to display the logged-in user on every page.
- **`static/nav.js`** — shared script included on all pages. Calls `/api/me` and renders a username + Logout button when authenticated, or a Login link when not. Defines `window.authedFetch` — a `fetch` wrapper that redirects to `/login?next=<path>` on HTTP 401. Replaces the old `prompt()`-based login flow in `index.html`.
- **`static/login.html`** — dedicated login page served at `GET /login`; redirects to `?next=` path after successful login.
- **`python-dotenv`** — added to `requirements.txt`; `load_dotenv()` called at the top of `main.py` so `.env` values are loaded before the credential check in the lifespan.
- **`update_camera_frequency()` parallel** (`app/routes/system.py`) — replaced sequential `for` loop with `asyncio.gather()`. 50 cameras: 250 s → ~5 s.
- **UTF-8 console logging** (`app/log.py`) — `sys.stderr.buffer` wrapped in a UTF-8 `TextIOWrapper` at import time; `RotatingFileHandler` uses `encoding='utf-8'`. Fixes `UnicodeEncodeError` on Windows cp1252 consoles for startup banner box-drawing characters.

### Added — BMD Camera Control
Inspired by [BM-Camera-Control-WebUI](https://github.com/DylanSpeiser/BM-Camera-Control-WebUI) by Dylan Speiser. That project documents the Blackmagic REST API surface, normalised lens ranges, BCD timecode decoding, and the per-property GET/PUT pattern. CCD proxies all requests through the backend so browsers talk to CCD, not directly to cameras.

- **`GET /api/bmd/{ip}/state`** — fetches all ~20 BMD properties concurrently with `asyncio.gather`; returns lens, video, color correction, transport, presets, timecode (BCD-decoded to HH:MM:SS:FF), drive remaining (formatted).
- **Lens** — `GET/PUT /api/bmd/{ip}/lens/focus|iris|zoom` (normalised 0–1); `POST .../lens/focus/auto` triggers autofocus.
- **Video/Exposure** — white balance (Kelvin + auto trigger), WB tint, gain (dB), ISO, shutter (speed denominator or angle × 100), ND filter stop, auto exposure mode/type.
- **Color Correction** — `GET/PUT` for lift, gamma, gain, offset (luma + R/G/B per wheel); contrast (pivot + adjust); color (hue + saturation); luma contribution.
- **Transport** — `POST .../transport/play|stop`; `GET .../transport/timecode`; `PUT .../record`.
- **Presets** — `GET .../presets` (list `.cset` files); `GET/PUT .../presets/active`.
- **`static/bmd.html`** at `GET /bmd` — left sidebar with camera list (live recording/online dot, preset dropdown); transport card (pulsing record button, timecode, drive remaining, play/stop); lens card (focus/iris/zoom sliders, Auto Focus button); exposure card (WB presets + Kelvin slider + Auto WB, WB tint, gain buttons, ISO buttons, shutter input, ND buttons, AE mode selector); color correction card (LRGB inputs per wheel + contrast/color/luma sliders + Reset All).
- **`app/cameras/blackmagic.py`** — `get_full_state()`, `api_get()`, `api_put()` helpers; `_bcd_to_timecode()` BCD decoder; `_fmt_drive()` drive-remaining formatter.
- **BMD nav link** added to all 10 pages.

### Fixed / Security
- **Route authentication** (`app/routes/auth.py`, `main.py`) — `require_auth` FastAPI dependency applied at `include_router()` level for all sensitive routers. Unauthenticated browser requests redirect to `/login`; API callers receive `401 {"detail":"Not authenticated"}`.
- **CORS** (`main.py`) — replaced `allow_origins=["*"]` with `ALLOWED_ORIGINS` env var (default: `http://localhost:5000`). Documented in `.env.example`.
- **DB column migration** — `init_db()` calls `_migrate()` after `create_all`. Checks `PRAGMA table_info` for each expected column and issues `ALTER TABLE ADD COLUMN` only when missing. Fixes `no such column: camera.maintenance` on databases created before v1.2.0.
- **WebSocket auth TypeError** — `require_auth` now accepts `HTTPConnection` (Starlette base class shared by `Request` and `WebSocket`). Fixes `TypeError: require_auth() missing 1 required positional argument` on WebSocket upgrade requests.
- **401 browser redirect** — exception handler in `main.py` redirects to `/login?next=<path>` for requests with `Accept: text/html`; returns JSON for API callers.

### Performance
- **Staggered status polling** (`app/services/status.py`) — cameras polled in batches of 15 with 0.5 s between batches. Eliminates the 150-camera simultaneous burst that caused switch queue spikes and false offline readings.
- **WebSocket parallel broadcast** (`app/log.py`, `app/services/status.py`) — `broadcast_log()` and `broadcast_status()` replaced sequential `for` loops with `asyncio.gather()`. All connected dashboards updated simultaneously.

### Frontend
- All 10 HTML pages updated with `<span id="currentUser">` in nav and `<script src="/static/nav.js">` at page end.
- `theme.js`: emoji moon/sun icons replaced with "Light"/"Dark" text labels.
- `index.html`: removed inline `showLogin()` / `logout()` prompt dialogs.
- `scene_settings.html`: emoji scene icons replaced with "DAY"/"IR" text labels.

### Not included (deferred)
- aiohttp connection pooling — deferred; `status.py` still creates per-request sessions.
- Parallel `apply_camera_format` (phased gather) — deferred; still sequential per-camera.
- Unified `CameraState` dataclass — deferred; four separate dicts remain in `app/state.py`.
- Async SQLAlchemy / aiosqlite — deferred; synchronous sessions remain.

---

## [v1.2.0] — 2026-06-14

### Added
- **Item 4** — Tally overlay on main dashboard: camera cards show red/green border + PGM/PVW badge when TSL tally is active; polls `/api/routing/tally` every 3s
- **Item 5** — Maintenance mode per camera: `Camera.maintenance` bool field; when True, offline alerts are suppressed (events still recorded); dashboard shows dimmed indicator
- **Item 6** — CameraEvent retention: nightly background task prunes events older than `event_retention_days` AppSetting (default 30 days)
- **Item 7** — `GET /health` endpoint returns `{"status":"ok","cameras_total":N,"cameras_online":M}`; Docker `healthcheck:` added to docker-compose.yml using curl
- **Item 8** — Per-camera BMD bearer token: `Camera.auth_token` field; `BlackmagicDriver._auth_headers(ip)` checks location_map for per-camera token before falling back to `BMD_API_TOKEN` env var
- **Item 9** — Pre-show readiness check: `GET /api/monitoring/readiness` lists active non-maintenance cameras that are currently offline
- **Item 10** — Prometheus metrics: `GET /metrics` in text format; gauges for cameras_total, cameras_online, cameras_offline, cameras_on_pgm, cameras_on_pvw, per-camera latency + online status
- **Item 12** — SQLite WAL mode: `PRAGMA journal_mode=WAL` applied via SQLAlchemy event hook on every connection
- **Item 13** — Database backup: `GET /api/system/backup` streams `ccd.db` as a file download
- **Item 14** — RawPanel TCP server (`app/services/rawpanel.py`): listens on port 9923 for SKAARHOJ UniSketch TCP Client connections; handles button presses (HWC#N=Down/Up), keeps panel active (ActivePanel=1), dispatches to ptz_home / scene_recall / bulk_home actions; HWC→action map in AppSetting `rawpanel_hwc_map` JSON
- **Item 15** — Scheduled actions (`app/services/maintenance.py`): background task checks time every minute against `schedule_home_hhmm` and `schedule_synctime_hhmm` AppSettings; fires bulk PTZ home or time sync at the configured time

### Changed
- **Item 8** — `Camera.maintenance` + `Camera.auth_token` fields added to DB model and propagated through `load_from_db()` and `CameraPayload`
- **Item 3** — Startup rejects default credentials (`admin:12345` / `super_secret_key`) unless `DEV_MODE=true`; `.env.example` updated with `DEV_MODE` key
- `app/routes/health.py` — new file consolidating health check, Prometheus metrics, and DB backup

### Fixed
- **Item 1** — `apply_camera_format`, `update_camera_frequency`, `update_name`: all `requests.get()` calls wrapped in `asyncio.to_thread()` — no longer blocks the event loop
- **Item 2** — `sync_time`: sequential camera loop replaced with `asyncio.gather()` — 150 cameras now sync concurrently instead of one-by-one
- **Item 12** — SQLite WAL mode prevents read-write contention between status polling (writes) and monitoring API (reads)

### Documentation
- `docs/roadmap.md`: added full v1.2.0 section with spec for all 15 items
- `docs/known-issues.md`: removed resolved items 1–3 from active list; added v1.2.0 resolved table
- GitHub issues #9–#22 created (one per item); #18 (Tailwind CDN) closed immediately as already resolved

---

## [v1.1.0] — 2026-06-14

### Added
- **SW-P08** asyncio TCP client (`app/services/swp08.py`) — full DLE framing, take/interrogate, auto-reconnect
- **Ember+** Node.js bridge (`bridge/emberplus_bridge.js` + `app/services/emberplus.py`) — spawns `node-emberplus` subprocess, JSON IPC over stdin/stdout
- **TSL UMD** UDP receiver (`app/services/tsl.py`) — v3.1 (18-byte, 4 tally bits) and v5.0 (variable, Off/Red/Green/Amber per position)
- **Routing page** (`/routing`) — SW-P08/Ember+/TSL config, live crosspoint table, tally state, manual take form
- **Webhook alerts** (`app/services/alerts.py`) — HTTP POST on every camera online/offline transition; URLs in AppSetting `alert_webhooks`
- **Adaptive polling** (`fast_recovery_poll`) — second 2s loop for offline cameras; recovery detection from ≤10s → ≤2s
- **CameraEvent table** — persists every online/offline and tally on/off transition with timestamp for history and uptime calculation
- **Monitoring dashboard** (`/monitoring`) — fleet stats, most-used cameras by PGM tally time (24h/7d/30d), worst uptime cameras, event timeline
- **Snapshot grid** (`/snapshots`) — rotating 5-per-5s round-robin across full fleet; tally-aware borders (red=PGM, green=PVW)
- **Dashboard filter/search** — All / Offline / High latency filter + real-time search by number, name, IP; localStorage-persisted
- **Bulk camera operations** (`POST /api/cameras/bulk/command`) — fan-out with `asyncio.gather`, checkbox select per camera and per location
- **Monitoring API** (`app/routes/monitoring.py`) — `/api/monitoring/fleet`, `/most-used`, `/worst-cameras`, `/uptime`, `/events/{ip}`, `/timeline`
- `docs/roadmap.md` — full spec for A–H monitoring improvements
- GitHub issues #1–#8 tracking each roadmap item

### Changed
- `router.py` renamed to `command_dispatcher.py` — eliminates naming collision with FastAPI `APIRouter`
- `broadcast_status` now sends delta only (changed entries) to existing WebSocket connections; new connections still receive full snapshot
- `main.py` starts `fast_recovery_poll` background task alongside the normal 10s polling loop
- All pages updated with Snapshots and Monitoring nav links

### Fixed
- `router.py` / `APIRouter` naming ambiguity that forced unnecessary import aliases in `main.py`

---

## [v1.0.0] — 2026-06-13

### Added
- `app/` package structure — all application logic organised into focused modules
- `app/cameras/base.py` — abstract `CameraDriver` and `CommandTranslator` interfaces
- `app/cameras/panasonic.py` — full Panasonic driver (ping, send_command, get_info, get_snapshot, sync_time)
- `app/cameras/sony.py` — Sony FR7 driver (ping, get_info, sync_time; no snapshot)
- `app/cameras/blackmagic.py` — Blackmagic Studio Camera Micro driver (ping, get_info, REST control; no snapshot or time sync)
- `app/cameras/blackmagic.py` — `get_extended_info`: transport state, drive remaining time, lens iris/zoom/focus
- `app/cameras/blackmagic.py` — `set_recording`: start/stop recording via REST v1 `/transports/0/record`
- `controllers/sony_controller.py` — Sony CGI command translator
- `controllers/blackmagic_controller.py` — BMD REST command translator (zoom, focus, iris, gain, shutter, record, white balance)
- `app/db.py` + `app/db_models.py` — SQLite inventory via SQLModel; Camera table with typed columns including `camera_type` and LRC fields
- `app/db_models.py` — `AppSetting` key-value table for persisted discovery configuration
- `app/services/inventory.py` — CSV → DB upsert (`import_csv_to_db`), DB → `location_map` (`load_from_db`), CSV export (`export_db_to_csv`)
- `app/services/technitium.py` — Technitium DNS REST client: DHCP lease query, A record write/delete
- `app/services/discovery.py` — three-strategy camera discovery: mDNS (`zeroconf`), Technitium DHCP, IP range (CIDR). In-memory pending queue.
- `app/routes/discovery.py` — `/api/discovery/*`: settings CRUD, scan trigger, pending list, approve (→ inventory + optional DNS write), dismiss
- `app/routes/bmd.py` — `GET /api/bmd/{ip}/extended`, `POST /api/bmd/{ip}/record`
- `app/config.py` — all paths, constants, format/frequency maps centralised
- `app/state.py` — single source of truth for all runtime state
- `app/log.py` — logger setup, `log_event`/`log_error` with async WebSocket broadcast
- `static/css/tokens.css` — 20 CSS custom properties for light/dark mode design system
- `static/theme.js` — exported `setupDarkMode()` / `toggleDarkMode()` functions shared across all pages
- `static/discovery.html` — discovery config (Technitium URL/token/zone, mDNS, IP ranges) + scan trigger + pending approval table with modal
- `.gitignore`, `.gitattributes`, `.env.example` — version control foundations
- `.github/workflows/ci.yml` — syntax + import check on every push to master / PR
- `.github/workflows/release.yml` — auto GitHub Release with generated notes on `v*.*.*` tag push
- `docs/architecture.md` — full system architecture reference
- `docs/adding-camera-types.md` — step-by-step guide to implement a new camera driver
- `docs/features.md` — comprehensive feature reference for all CCD capabilities
- `docs/known-issues.md` — active bugs, resolved bugs table, design decisions
- `CHANGELOG.md` — this file

### Changed
- `main.py` reduced from ~1100 lines to ~50 lines (entry point only)
- `main.py` — `reload=False` to avoid Python 3.13/Windows WMI crash in uvicorn reloader subprocess
- `router.py` updated to use `get_driver()` registry and support all three controller types
- `app/services/status.py` — uses `driver.ping()` and `driver.get_info()` instead of inline HTTP
- `app/services/snapshot.py` — uses `driver.get_snapshot()` instead of inline MJPEG code
- `app/routes/system.py` — `sync_time` now delegates to `driver.sync_time()`, removing the model-specific `if/elif` chain
- `docker-compose.yml` — mounts `ccd.db` as a named volume so the DB survives container rebuilds; removed `CameraSetup.csv` mount (DB is now the source of truth)
- `static/index.html` — latency colours unified to 5-tier system; fixed Heatmap button hover colour bug; `toggleDarkMode` no longer duplicated inline; Discovery nav link added
- `static/heatmap.html` — duplicate `<style>` block removed; latency colours unified; Discovery nav link added
- `static/settings.html` — was dark-only hardcoded; now supports light/dark toggle with FOUC prevention; Discovery nav link added
- `static/edit.html` — linked to tokens.css; Discovery nav link added
- `static/scene_settings.html` — Discovery nav link added

### Fixed
- `static/theme.js` `setupDarkMode()` now adds `body.ready` — all pages had `opacity: 0` with no trigger to make them visible
- Double `lifespan()` definition — first was dead code
- `sync_time` compared status dict to plain string `"online"` — all cameras were silently skipped
- `time.sleep(20)` blocking the async event loop in `apply_camera_format`
- `asyncio.create_task()` called from sync `log_event` — crashed outside event loop
- `connected_clients` and `location_lock` each defined twice
- Bare `except:` swallowing `KeyboardInterrupt` on WebSocket paths
- `set.remove()` on disconnect raising `KeyError` when client already removed (changed to `discard()`)

### Removed
- `versions/` directory (`app_v1.py` through `app_v4.py`) — superseded by git history
- Dated backup HTML files from `static/` (`index26062025.html`, `edit26062025.html`, etc.)
- Duplicate/dead code in `main.py` (duplicate imports, duplicate state declarations, dead lifespan)

---

## [baseline] — pre-2026

Original single-file FastAPI application (`main.py`, ~1100 lines) with:
- Panasonic PTZ camera control and status monitoring
- CSV-based camera inventory (`CameraSetup.csv`)
- WebSocket status and log broadcast
- Scene management (apply, copy, upload)
- Video format management with frequency domain switching
- Time synchronisation
- In-browser CSV editor
- LRC TCP socket integration (partial)
- Plain HTML + Tailwind CSS frontend (index, settings, heatmap, edit views)
