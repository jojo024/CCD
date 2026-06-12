# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**Camera Control Dashboard (CCD)** — a Python FastAPI web application for monitoring and controlling Panasonic PTZ cameras across distributed locations. Supports 150+ cameras via HTTP commands, with real-time status updates over WebSocket and a browser-based dashboard. Future iterations will add Sony FR7 and Blackmagic Design camera support.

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

## Architecture

Full details in [docs/architecture.md](docs/architecture.md). Summary:

### Entry Point (`main.py`)
48-line entry point. Creates the FastAPI app, registers routers, runs `init_db()` + `import_csv_to_db()` + `load_from_db()` in the lifespan, then starts the 10-second camera polling loop.

### Command Flow
`POST /camera/control` → `router.py` → `controllers/panasonic_controller.py` (translate command dict → protocol string) → `app/cameras/panasonic.py` (send HTTP to camera).

### Camera Drivers (`app/cameras/`)
Abstract base in `app/cameras/base.py` (CameraDriver). Each camera brand implements: `ping`, `send_command`, `get_info`, `get_snapshot`, `sync_time`. Driver registry in `app/cameras/__init__.py` — `get_driver("panasonic")` returns the singleton. See [docs/adding-camera-types.md](docs/adding-camera-types.md) to add Sony/BMD.

### Camera Inventory
`CameraSetup.csv` → SQLite (`ccd.db`, `Camera` table via SQLModel). On startup the CSV is upserted into the DB, then `load_from_db()` rebuilds `state.location_map`. All runtime reads use `location_map`. Key columns: `URL` (ip/hostname), `CAM NUMBER`, `LOCATION`, `NAME`, `Cam Type`.

### Module Layout
```
app/config.py        paths, constants, format/freq maps
app/state.py         all shared in-memory state and locks
app/models.py        Pydantic request models
app/log.py           logger, log_event/log_error, broadcast_log
app/db.py            SQLite engine + session helper
app/db_models.py     Camera SQLModel table + CAM_TYPE_TO_DRIVER map
app/cameras/         abstract driver + per-brand implementations
app/services/        status polling, snapshot, inventory (CSV↔DB)
app/routes/          one file per concern (cameras, scenes, inventory, system, auth)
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
