# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**Camera Control Dashboard (CCD)** — a Python FastAPI web application for monitoring and controlling PTZ cameras across distributed locations. Supports 150+ cameras via HTTP, with real-time status updates over WebSocket and a browser-based dashboard. Camera types supported: Panasonic (AW-UE150/UE70/HE130/HR140), Sony FR7, Blackmagic Studio Camera Micro.

## Commands

```bash
# Install dependencies
pip install -r requirements.txt

# Run locally (port 5000)
python main.py

# Run via Docker (required for LAN camera access in production)
docker-compose build
docker-compose up
```

There is no test suite. Validation is done manually against live or simulated cameras.
CI runs a syntax + import check on every push to master (see `.github/workflows/ci.yml`).

## Architecture

Full details in [docs/architecture.md](docs/architecture.md). Summary:

### Entry Point (`main.py`)
~70-line entry point. Creates the FastAPI app, registers routers, runs `init_db()` in lifespan, seeds the DB from CSV on first run only (subsequent starts skip the CSV), then `load_from_db()` rebuilds `state.location_map` and starts the 10-second camera polling loop.

### Command Flow
`POST /camera/control` → `command_dispatcher.py` → `controllers/panasonic_controller.py` (translate command dict → protocol string) → `app/cameras/panasonic.py` (send HTTP to camera).

### Camera Drivers (`app/cameras/`)
Abstract base in `app/cameras/base.py` (CameraDriver). Each camera brand implements: `ping`, `send_command`, `get_info`, `get_snapshot`, `sync_time`. Driver registry in `app/cameras/__init__.py` — `get_driver("panasonic")` returns the singleton. See [docs/adding-camera-types.md](docs/adding-camera-types.md) to add new types.

Blackmagic driver also exposes `get_extended_info(ip)` (recording state, drive remaining, lens) and `set_recording(ip, bool)` — used by `app/routes/bmd.py`.

### Camera Inventory
SQLite (`ccd.db`, `Camera` table via SQLModel) is the **source of truth**. On first startup (empty DB) `CameraSetup.csv` is upserted as seed data if one is present (next to the executable, or in the project root from source). It is site-specific, so it is git-ignored and not bundled; `CameraSetup.example.csv` shows the format. After that the DB is authoritative — edits via the Inventory UI or `POST /api/cameras` write directly to the DB. `GET /get_csv` exports the current DB to CSV on demand.

New cameras can also be added via the **discovery system** (`/discovery`): scans mDNS, Technitium DHCP leases, and CIDR ranges, then presents found devices for approval. Approved cameras are added to the DB and optionally written as DNS A records via Technitium.

### Module Layout
```
app/config.py          paths, constants, format/freq maps
app/state.py           all shared in-memory state and locks
app/models.py          Pydantic request models
app/log.py             logger, log_event/log_error, broadcast_log
app/db.py              SQLite engine + session helper
app/db_models.py       Camera + AppSetting SQLModel tables; CAM_TYPE_TO_DRIVER map
app/cameras/           abstract driver + per-brand implementations
app/services/
  status.py            camera polling loop, ping, model info, WS broadcast
  snapshot.py          JPEG snapshot via driver
  inventory.py         CSV↔DB sync, location_map population
  technitium.py        Technitium DNS REST client (DHCP leases, A record write/delete)
  discovery.py         3-strategy scanner (mDNS / DHCP / CIDR) + pending queue
  swp08.py             SW-P08 asyncio TCP client (DLE framing, take, interrogate, auto-reconnect)
  emberplus.py         Ember+ bridge — manages Node.js subprocess (bridge/emberplus_bridge.js)
  tsl.py               TSL UMD v3.1 + v5.0 UDP tally receiver; writes CameraEvent on tally transitions
  alerts.py            Webhook alert service — fires on camera online/offline transitions
app/routes/
  auth.py              POST /login, /logout
  cameras.py           camera control, status, WebSocket endpoints
  scenes.py            scene apply / send / copy / upload
  inventory.py         CSV upload/download, in-browser edit, CRUD API
  system.py            time sync, format change, log management, page serving
  discovery.py         /api/discovery/* (settings, scan, pending, approve, dismiss)
  bmd.py               /api/bmd/* — full BMD REST proxy (state, lens, video, color, transport, presets)
  routing.py           /api/routing/* (status, settings, take, interrogate, tally)
  monitoring.py        /api/monitoring/* (events, uptime, most-used, fleet summary, timeline)
bridge/
  emberplus_bridge.js  Node.js Ember+ client (node-emberplus); JSON IPC with Python
  package.json         node-emberplus ^2.6.0 dependency
static/
  index.html           main dashboard (filter/search bar, bulk command select, tally overlays)
  heatmap.html         full-page camera status grid
  snapshots.html       rotating snapshot grid (5 cameras/5s, tally-aware borders, click to expand)
  monitoring.html      health dashboard: fleet stats, most-used cameras, worst uptime, event timeline
  routing.html         routing protocol config + live crosspoint + tally status
  discovery.html       discovery config + pending approval UI
  settings.html        format / time sync / scene settings
  edit.html            in-browser camera inventory editor
  scene_settings.html  scene definition editor
  bmd.html             BMD camera control panel (lens, exposure, color correction, transport, presets)
  login.html           login page (served at GET /login; redirects to ?next= after success)
  nav.js               shared auth widget — calls /api/me, shows user + Logout on every page
  theme.js             dark/light mode toggle helpers (import in each page's module script)
  ws.js                WebSocket helpers (connectStatusWS)
  dot-utils.js         latency colour tier helpers (5-tier: 20/50/100/200 ms thresholds)
  css/tokens.css       design tokens (colours, spacing, latency tiers)
  css/app.css          component styles (nav, cards, tables, buttons, badges)
```

### Real-time Updates
- `/ws/status` — broadcasts camera health, latency, model every 10 s
- `/ws/logs` — streams log lines; `log_event()` / `log_error()` auto-broadcast

### Routing Protocols
Three protocols for interfacing with routing matrices and tally systems, all started conditionally in the lifespan based on `AppSetting` flags:

- **SW-P08** — asyncio TCP, DLE-framed binary. `swp08_enabled=true` + `swp08_host`. Sends take commands and receives unsolicited crosspoint updates.
- **Ember+** — Node.js subprocess (`bridge/`). `emberplus_enabled=true` + `emberplus_host`. Run `npm install` in `bridge/` once. Auto-discovers matrix node or follows `emberplus_path`.
- **TSL UMD** — UDP tally receiver, v3.1 (18-byte) and v5.0 (variable). `tsl_enabled=true` + `tsl_port` (default 8900). Updates `state.tally_state` per camera IP via `tally_address_map`.

Configure all three via `PUT /api/routing/settings`. See `/routing` page for live crosspoint and tally status.

### Known Issues
See [docs/known-issues.md](docs/known-issues.md) for the full list. Active issues as of v1.3.0 (in progress): async SQLAlchemy migration pending, aiohttp connection pooling pending, `apply_camera_format` still sequential per-camera. All blocking `requests` calls were fixed in v1.2.0.

## Blackmagic Design Camera Protocol

Base URL: `http://{ip}/control/api/v1/`
Auth: Bearer token per camera (`Camera.auth_token` DB field, falls back to `BMD_API_TOKEN` env var).
Firmware requirement: 8.6+ for Pocket Cinema cameras; Studio Camera Micro from launch firmware.

All BMD control goes through CCD as a proxy — browsers talk to CCD, CCD talks to cameras.
The `/api/bmd/{ip}/state` endpoint fetches ~20 properties concurrently in one call.

Key property paths (relative to base URL):
- `lens/focus`, `lens/iris`, `lens/zoom` — normalised 0-1 float
- `lens/focus/doAutoFocus`, `video/whiteBalance/doAuto` — PUT with empty body to trigger
- `video/whiteBalance` — Kelvin int; `video/gain` — dB int; `video/iso` — ISO int
- `video/shutter` — `{shutterSpeed: int}` (denominator) or `{shutterAngle: int}` (degrees × 100)
- `video/ndFilter` — stop count int (0 = clear)
- `video/autoExposure` — `{mode: "Off"|"Continuous"|"OneShot", type: ""|"Iris"|"Shutter"}`
- `colorCorrection/lift|gamma|gain|offset` — `{luma, red, green, blue}` floats; gain neutral = 1.0
- `colorCorrection/contrast` — `{pivot: 0-1, adjust: 0-2}`; adjust neutral = 1.0
- `colorCorrection/color` — `{hue: -1 to 1, saturation: 0-2}`
- `transports/0/record` — `{recording: bool}`; `transports/0/timecode` — BCD int
- `presets` — `{presets: [filename.cset, ...]}`; `presets/active` — `{preset: filename.cset}`

Timecode is returned as a BCD-encoded integer — `_bcd_to_timecode()` in `blackmagic.py` decodes it.
Snapshots and clock-set are not available in REST API v1; `get_snapshot()` returns None, `sync_time()` returns False.

**Reference:** API surface and BCD timecode handling inspired by
[DylanSpeiser/BM-Camera-Control-WebUI](https://github.com/DylanSpeiser/BM-Camera-Control-WebUI).

## Camera Protocol (Panasonic)

- `http://{ip}/cgi-bin/aw_ptz?cmd=...` — PTZ commands (strings starting with `#`)
- `http://{ip}/cgi-bin/aw_cam?cmd=...` — general commands
- All protocol logic lives in `app/cameras/panasonic.py` and `controllers/panasonic_controller.py`

## Releases

Tagged releases on GitHub (e.g. `v1.0.0`). To cut a new release:
```bash
git tag v1.x.x
git push origin v1.x.x
```

GitHub Actions (`.github/workflows/release.yml`) automatically:
1. Builds a self-contained executable for **Linux (amd64)** and **Windows (amd64)** using PyInstaller.
2. Computes a SHA-256 checksum for each binary.
3. Uploads both binaries + a combined `checksums.txt` to the GitHub Release.
4. Creates the Release as a draft first; once all assets are uploaded `checksums.txt` is pushed and the release is published.

### Release assets

| File | Platform |
|------|----------|
| `ccd-linux-amd64` | Linux x86-64 |
| `ccd-windows-amd64.exe` | Windows x86-64 |
| `ccd-linux-amd64.sha256` | SHA-256 for the Linux binary |
| `ccd-windows-amd64.sha256` | SHA-256 for the Windows binary |
| `checksums.txt` | All checksums concatenated |

### What's bundled in the binary

PyInstaller packages the following into a single `--onefile` executable:

- All Python dependencies from `requirements.txt`
- `static/` — HTML/CSS/JS web UI (served by FastAPI at `/static`)
- `uvicorn` and all sub-modules (collected in full to avoid dynamic-import misses)
- `zeroconf` and all sub-modules (required for mDNS camera discovery)

**Not bundled:** The Ember+ bridge (`bridge/`) requires a separate Node.js runtime. Copy the `bridge/` directory alongside the binary and run `npm install` inside it if Ember+ support is needed.

### Runtime file layout

When the binary runs, PyInstaller extracts bundled assets to a temporary directory. Writable runtime data is stored **next to the executable**:

```
ccd-linux-amd64          ← the binary
CameraSetup.csv          ← optional, seeds an empty DB on first run
ccd.db                   ← SQLite database (created on first run)
snapshots/               ← camera JPEG snapshots
logs/
  system.log
bridge/                  ← optional, for Ember+ support
  emberplus_bridge.js
  node_modules/
```

This split is handled in `app/config.py` via the `sys.frozen` / `sys._MEIPASS` check.

### Building locally

```bash
pip install pyinstaller
# Linux:
pyinstaller --onefile --name ccd-linux-amd64 \
  --add-data "static:static" \
  --collect-all uvicorn --collect-all zeroconf \
  --hidden-import=anyio._backends._asyncio \
  --hidden-import=email.mime.text --hidden-import=email.mime.multipart \
  main.py

# Windows (run in cmd or PowerShell):
pyinstaller --onefile --name ccd-windows-amd64 ^
  --add-data "static;static" ^
  --collect-all uvicorn --collect-all zeroconf ^
  --hidden-import=anyio._backends._asyncio ^
  --hidden-import=email.mime.text --hidden-import=email.mime.multipart ^
  main.py
```

Output lands in `dist/`.

---

## Self-update system

The packaged binary can update itself from GitHub Releases without any external tooling.

### How it works

1. **Version injection** — the release workflow writes the git tag to a `VERSION` file and bundles it into the binary via `--add-data "VERSION:."`. At startup, `app/version.py` reads it from `sys._MEIPASS`; the string is exposed as `app.version.VERSION`.

2. **Background checker** — `app/services/updater.start_background_checker()` is started in the FastAPI lifespan. It waits 90 s after startup then checks the GitHub Releases API (`/repos/jojo024/CCD/releases/latest`) once every 24 h. The result is cached in memory.

3. **API** (`app/routes/update.py`):
   | Endpoint | Auth | Purpose |
   |----------|------|---------|
   | `GET /api/health` | public | Health probe; includes `version` field so the frontend can detect when the restarted server is on the new build |
   | `GET /api/version` | any user | Cached check status: current/latest version, `update_available`, release URL/notes |
   | `POST /api/update/check` | any user | Forces an immediate re-check against GitHub |
   | `POST /api/update/apply` | admin only | Downloads, verifies, and applies the update |

4. **Apply flow** (`app/services/updater.apply()`):
   - Fetches `/releases/latest` to get asset URLs.
   - Downloads the platform binary (`ccd-linux-amd64` or `ccd-windows-amd64.exe`).
   - Verifies SHA-256 against `checksums.txt` (abort on mismatch).
   - Writes the new binary to disk alongside the current one.
   - Schedules `_deferred_relaunch` (1.5 s delay so the HTTP response can flush).
   - `POST /api/update/apply` returns `200 {"status":"updating"}`.
   - After 1.5 s the process replaces its binary and restarts:
     - **Linux** — atomic rename (`exe → exe.bak`, `tmp → exe`), then `subprocess.Popen` + `os._exit(0)`.
     - **Windows** — writes a self-deleting `.bat` that waits ~3 s, `move /Y`s the `.new` file over the exe, and relaunches. Current process calls `os._exit(0)`.

5. **Frontend** — `static/settings.html` (About/Updates section at `#updates`) polls `GET /api/version` and shows:
   - Current version.
   - "Check for updates" button (any logged-in user).
   - "Apply update" button (admin only, when an update is available in a packaged build).
   - After clicking Apply, polls `GET /api/health` every 2 s until `version === latest_version`, then reloads.
   - `static/nav.js` injects a small `"↑ update"` badge into every page's nav bar when `update_available` is true.

### In dev / Docker

`can_self_update()` is `False` in dev and Docker (no `sys.frozen`). The check and version endpoints still work, but `POST /api/update/apply` returns `400`. Update Docker images or the source normally.

---

## Workflow

### How we plan versions

1. **Identify items** — Problems, improvements, and new features go into `docs/roadmap.md` under a versioned section (e.g. `## v1.3.0 — ...`). Each item gets: a short title, the affected files, the problem description, and the proposed fix.

2. **Prioritize** — Each version section ends with a priority table: `# | Item | Effort | Why now`. Items are ordered by urgency × value. Security and event-loop-safety issues always top the list.

3. **Create GitHub issues** — One issue per item, labelled `enhancement` (or `bug` for fixes). The issue body can reference the roadmap item. Issue numbers go in the CHANGELOG entry when resolved.

4. **Implement** — Group items into a single commit or small set of commits. The commit message follows `feat: description (items X–Y)` or `fix: description`. No half-done items — each roadmap entry is either fully implemented or not started.

5. **Document as you go** — Resolved items move from "Active Issues" to the dated resolved table in `docs/known-issues.md`. The roadmap section gets a `> **Status:** All items implemented in vX.Y.Z. GitHub issues #N–#M closed.` footer.

### How we release

1. **Update CHANGELOG.md** — Add a `## [vX.Y.Z] — YYYY-MM-DD` section. Group changes under `### Added`, `### Changed`, `### Fixed`, `### Documentation`.

2. **Update docs** — Ensure `docs/roadmap.md` and `docs/known-issues.md` reflect the release state.

3. **Commit** — `git commit -m "chore: bump CHANGELOG for vX.Y.Z"`

4. **Tag and push** — `git tag vX.Y.Z && git push origin vX.Y.Z`. GitHub Actions auto-creates the Release with generated notes.

### Versioning scheme

`vMAJOR.MINOR.PATCH`

- **MAJOR** — breaking changes to DB schema, API, or Docker setup requiring manual migration steps.
- **MINOR** — new capabilities, new pages, new protocol support, or significant reliability improvements. Backwards-compatible.
- **PATCH** — bug fixes and minor tweaks with no new features.

Current history: `v1.0.0` (initial stable) → `v1.1.0` (monitoring A–H) → `v1.2.0` (reliability, security, protocols items 1–15).

### Where things live

| What | Where |
|------|-------|
| Future improvements | `docs/roadmap.md` (versioned sections) |
| Known bugs / debt | `docs/known-issues.md` |
| Release notes | `CHANGELOG.md` |
| Architecture decisions | `docs/architecture.md` + known-issues.md Design Decisions section |
| Per-brand camera protocol notes | `docs/adding-camera-types.md` |
