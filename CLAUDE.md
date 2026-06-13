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
SQLite (`ccd.db`, `Camera` table via SQLModel) is the **source of truth**. On first startup (empty DB) `CameraSetup.csv` is upserted as seed data. After that the DB is authoritative — edits via the Inventory UI or `POST /api/cameras` write directly to the DB. `GET /get_csv` exports the current DB to CSV on demand.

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
app/routes/
  auth.py              POST /login, /logout
  cameras.py           camera control, status, WebSocket endpoints
  scenes.py            scene apply / send / copy / upload
  inventory.py         CSV upload/download, in-browser edit, CRUD API
  system.py            time sync, format change, log management
  discovery.py         /api/discovery/* (settings, scan, pending, approve, dismiss)
  bmd.py               /api/bmd/{ip}/extended, /api/bmd/{ip}/record
static/
  discovery.html       discovery config + pending approval UI
  index.html           main dashboard
  settings.html        format / time sync / scene settings
  edit.html            in-browser camera inventory editor
  heatmap.html         full-page camera status grid
  scene_settings.html  scene definition editor
```

### Real-time Updates
- `/ws/status` — broadcasts camera health, latency, model every 10 s
- `/ws/logs` — streams log lines; `log_event()` / `log_error()` auto-broadcast

### Known Issues
See [docs/known-issues.md](docs/known-issues.md). Most critical: several routes still use blocking `requests` calls inside async handlers — wrapping in `asyncio.to_thread()` is tracked there.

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
GitHub Actions will automatically create a Release with generated notes.
