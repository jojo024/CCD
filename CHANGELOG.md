# Changelog

---

## [Unreleased — v1.3.0 in progress]

### Added
- **Item 8** — `update_camera_frequency()` now fans out all frequency-switch commands in parallel with `asyncio.gather()`. Previously sequential (50 cameras × 5 s = 250 s); now completes in ~5 s regardless of fleet size.
- **GET /api/me** — public endpoint returning `{"user":"<username>"}` or `{"user":null}`; used by the new shared nav widget to display the logged-in user on every page.
- **`static/nav.js`** — shared script included on all pages. Calls `/api/me` and renders a username + Logout button when authenticated, or a Login link when not. Replaces the old `prompt()`-based `showLogin()` in `index.html`.
- **`static/login.html`** — dedicated login page served at `GET /login`; redirects to `?next=` path after successful login.
- **`python-dotenv`** — added to `requirements.txt`; `load_dotenv()` called at the top of `main.py` so `.env` values (including `DEV_MODE`, `ADMIN_PASSWORD`, `SECRET_KEY`) are loaded before the lifespan credential check runs.

### Fixed / Security
- **Item 5** — Route authentication: `require_auth` FastAPI dependency applied at `include_router()` level for all sensitive routers. Unauthenticated browser requests redirect to `/login`, API callers receive `401 {"detail":"Not authenticated"}`.
- **Item 4** — CORS: replaced `allow_origins=["*"]` with `ALLOWED_ORIGINS` env var (default: `http://localhost:5000`). Documented in `.env.example`.
- **DB column migration** — `init_db()` now calls `_migrate()` after `create_all`. Checks `PRAGMA table_info` for each new column and issues `ALTER TABLE ADD COLUMN` only when missing. Fixes `no such column: camera.maintenance` on databases created before v1.2.0.
- **WebSocket auth TypeError** — `require_auth` now accepts `HTTPConnection` (Starlette base class for both `Request` and `WebSocket`) instead of `Request`. Fixes `TypeError: require_auth() missing 1 required positional argument` on WebSocket upgrade requests.

### Performance
- **Item 7** — Status polling now runs in staggered batches of 15 cameras with 0.5 s between batches. Eliminates the 150-camera thundering herd that could cause queue spikes on managed switches and false offline readings.
- **Item 3** — WebSocket parallel broadcast: `broadcast_log()` and `broadcast_status()` use `asyncio.gather()` — all dashboards receive updates simultaneously.

### Frontend
- All 9 HTML pages updated: `<span id="currentUser">` added to every `nav-actions` block; `nav.js` included at page end.
- `theme.js`: emoji moon/sun icons replaced with "Light" / "Dark" text labels.
- `index.html`: removed inline `showLogin()` / `logout()` prompt dialogs; nav widget handles auth display.
- `scene_settings.html`: sun/moon emoji scene icons replaced with "DAY" / "IR" text labels.

### BMD Camera Control (new feature)
Inspired by [BM-Camera-Control-WebUI](https://github.com/DylanSpeiser/BM-Camera-Control-WebUI) by Dylan Speiser.
That project documents the full Blackmagic REST API surface (v1 firmware 8.6+) and demonstrated
WebSocket-based real-time property subscriptions, normalised lens ranges, BCD timecode decoding,
and a per-property GET/PUT pattern for every camera parameter. CCD adapts this as a server-side
proxy so the browser talks to CCD rather than directly to cameras on the production LAN.

- **`GET /api/bmd/{ip}/state`** — fetches all 20 BMD properties concurrently via `asyncio.gather`
  (~2 s for a full panel refresh); returns lens, video, color correction, transport, presets,
  timecode (decoded to HH:MM:SS:FF), drive remaining (formatted).
- **Lens endpoints** — `GET/PUT /api/bmd/{ip}/lens/focus|iris|zoom` (normalised 0-1);
  `POST .../lens/focus/auto` triggers autofocus.
- **Video/Exposure endpoints** — white balance + auto WB trigger, WB tint, gain (dB), ISO,
  shutter (speed or angle mode), ND filter stop, auto exposure mode/type.
- **Color Correction endpoints** — `GET/PUT` for lift, gamma, gain, offset (all 4-channel
  luma/red/green/blue); contrast (pivot + adjust); color (hue + saturation); luma contribution.
- **Transport endpoints** — `POST .../transport/play|stop`; `GET .../transport/timecode`.
- **Presets** — `GET .../presets` (list .cset files); `GET/PUT .../presets/active`.
- **`static/bmd.html`** at `GET /bmd` — full camera control panel:
  - Left panel: BMD cameras from inventory with live recording/online indicator dots;
    preset dropdown.
  - Transport section: pulsing record button, HH:MM:SS:FF timecode, drive remaining,
    play/stop buttons.
  - Lens section: focus, iris (with f-stop label), zoom (with focal length label) sliders;
    Auto Focus button.
  - Exposure section: WB preset buttons (3200–7500 K) + Kelvin slider + Auto WB; WB tint
    slider; gain dB buttons; ISO buttons; shutter input; ND filter buttons; auto exposure
    mode selector.
  - Color correction section: lift/gamma/gain/offset per LRGB channel numeric inputs;
    contrast pivot + adjust sliders; color hue + saturation sliders; luma contribution
    slider; Reset All button (restores neutral values).
  - State polls every 3 s via `/api/bmd/{ip}/state`; uses `authedFetch` for 401 redirect.
- **`app/cameras/blackmagic.py`** — `get_full_state()`, `api_get()`, `api_put()` helpers;
  `_bcd_to_timecode()` BCD decoder; `_fmt_drive()` drive-remaining formatter.
- **`authedFetch` in `nav.js`** — 401-detecting fetch wrapper used by monitoring, snapshots,
  discovery, and BMD pages; redirects to `/login?next=<path>` on auth failure.
- **BMD nav link** added to all 10 pages.
- **UTF-8 console logging** — `app/log.py` now wraps `sys.stderr.buffer` in a UTF-8
  `TextIOWrapper` at import time so startup banners with box-drawing characters render
  correctly on Windows cp1252 consoles.

### Pending for v1.3.0
- Item 2 — aiohttp connection pooling (1 h)
- Item 9 — Parallelise `apply_camera_format` phased gather (45 min)
- Item 6 — Unified `CameraState` dataclass (2.5 h)
- Item 1 — Async SQLAlchemy / aiosqlite (4 h)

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
