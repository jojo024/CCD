# Changelog

---

## [Unreleased] — June 2026 rework

### Added
- `app/` package structure — all application logic organised into focused modules
- `app/cameras/base.py` — abstract `CameraDriver` and `CommandTranslator` interfaces
- `app/cameras/panasonic.py` — full Panasonic driver (ping, send_command, get_info, get_snapshot, sync_time)
- `app/cameras/sony.py` — Sony FR7 driver (ping, get_info, sync_time; no snapshot)
- `app/cameras/blackmagic.py` — Blackmagic Studio Camera Micro driver (ping, get_info, REST control; no snapshot or time sync)
- `controllers/sony_controller.py` — Sony CGI command translator
- `controllers/blackmagic_controller.py` — BMD REST command translator (zoom, focus, iris, gain, shutter, record, white balance)
- `app/db.py` + `app/db_models.py` — SQLite inventory via SQLModel; Camera table with typed columns including `camera_type` and LRC fields
- `app/services/inventory.py` — CSV → DB upsert (`import_csv_to_db`), DB → `location_map` (`load_from_db`), CSV export (`export_db_to_csv`)
- `app/config.py` — all paths, constants, format/frequency maps centralised
- `app/state.py` — single source of truth for all runtime state
- `app/log.py` — logger setup, `log_event`/`log_error` with async WebSocket broadcast
- `static/css/tokens.css` — 20 CSS custom properties for light/dark mode design system
- `static/theme.js` — exported `toggleDarkMode()` function (was inline copy on each page)
- `.gitignore`, `.gitattributes`, `.env.example` — version control foundations
- `docs/architecture.md` — full system architecture reference
- `docs/adding-camera-types.md` — step-by-step guide to implement a new camera driver
- `docs/features.md` — comprehensive feature reference for all CCD capabilities
- `docs/known-issues.md` — active bugs, resolved bugs table, design decisions
- `CHANGELOG.md` — this file

### Changed
- `main.py` reduced from ~1100 lines to ~50 lines (entry point only)
- `router.py` updated to use `get_driver()` registry and support all three controller types
- `app/services/status.py` — uses `driver.ping()` and `driver.get_info()` instead of inline HTTP
- `app/services/snapshot.py` — uses `driver.get_snapshot()` instead of inline MJPEG code
- `app/routes/system.py` — `sync_time` now delegates to `driver.sync_time()`, removing the model-specific `if/elif` chain
- `static/index.html` — latency colours unified to 5-tier system; fixed Heatmap button hover colour bug; `toggleDarkMode` no longer duplicated inline
- `static/heatmap.html` — duplicate `<style>` block removed; latency colours unified with dashboard
- `static/settings.html` — was dark-only hardcoded; now supports light/dark toggle with FOUC prevention
- `static/edit.html` — linked to tokens.css

### Fixed
- Double `lifespan()` definition — first was dead code
- `sync_time` compared status dict to plain string `"online"` — all cameras were silently skipped
- `time.sleep(20)` blocking the async event loop in `apply_camera_format`
- `asyncio.create_task()` called from sync `log_event` — crashed outside event loop
- `connected_clients` and `location_lock` each defined twice
- Bare `except:` swallowing `KeyboardInterrupt` on WebSocket paths
- `set.remove()` on disconnect raising `KeyError` when client already removed (changed to `discard()`)

### Removed
- `versions/` directory (app_v1.py through app_v4.py) — superseded by git history
- Dated backup HTML files from `static/` (index26062025.html, edit26062025.html, etc.)
- Duplicate/dead code in `main.py` (duplicate imports, duplicate state declarations, dead lifespan)

---

## [baseline] — Initial commit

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
