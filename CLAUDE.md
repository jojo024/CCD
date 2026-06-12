# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**Camera Control Dashboard (CCD)** — a Python FastAPI web application for monitoring and controlling Panasonic PTZ cameras across distributed locations. Supports 150+ cameras via HTTP commands, with real-time status updates over WebSocket and a browser-based dashboard.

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

### Core Application (`main.py`)
Single-file FastAPI app containing all REST and WebSocket endpoints, session authentication (hardcoded `admin:12345`), background tasks, and camera status polling. The lifespan handler loads `CameraSetup.csv` on startup and starts a 10-second polling loop that pings all cameras and broadcasts status over WebSocket.

### Command Flow
`POST /camera/control` → `router.py` → `cameras/panasonic.py` (HTTP sender) with command strings built by `controllers/panasonic_controller.py`. The router is pluggable by camera/controller type, but only Panasonic is currently implemented.

### Camera Inventory
`CameraSetup.csv` is the source of truth for all cameras. It is loaded into memory at startup and reloaded after CSV edits via the `/edit_csv` or `/upload_csv` endpoints. Key columns: `IP`, `CAM TYPE`, `LOCATION`, `NAME`.

### Real-time Updates
Two WebSocket endpoints serve the frontend:
- `/ws/status` — broadcasts camera health, latency, and model info every 10 seconds
- `/ws/logs` — streams log entries in real time via a custom `WebSocketHandler` injected into the Python logger

### LRC Integration (`routers/LRC.py`, `routers/lrc_runner.py`)
A TCP socket listener for Panasonic LRC (Live Routing Control) protocol. Maps LRC destination/source IDs to camera IPs via the CSV. Runs as an async background task alongside the FastAPI app.

### Frontend (`static/`)
Plain HTML + Tailwind CSS. No build step. WebSocket state managed in `ws.js`. Three main views: `index.html` (dashboard), `settings.html` (scene/format config), `edit.html` (CSV editor). Dark mode toggled via `theme.js` with `localStorage` persistence.

### Docker Notes
Uses `network_mode: host` in `docker-compose.yml` so the container can reach cameras on the LAN. Persistent volumes are mounted for `logs/`, `snapshots/`, and `scenefiles/`.

## Key Caches and Timing

| Cache | TTL |
|---|---|
| Camera online/offline status | 10 seconds |
| Camera model/version info | 1 hour |

Failure tolerance: a camera is marked offline after 2 consecutive ping failures.

## Camera Protocol

Panasonic PTZ cameras accept HTTP GET commands at two endpoints:
- `http://{ip}/cgi-bin/aw_cam?cmd=...` — general commands
- `http://{ip}/cgi-bin/aw_ptz?cmd=...` — PTZ-specific commands

Command strings are constructed in `controllers/panasonic_controller.py` and dispatched by `cameras/panasonic.py`.

This program will be optimized in the future for other camera types liek Sony, Blackmagic so everything needs to be future proof and optimized