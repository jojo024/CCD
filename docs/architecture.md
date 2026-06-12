# CCD Architecture

## Overview

Camera Control Dashboard (CCD) is a Python FastAPI application that manages
150+ Panasonic PTZ cameras across distributed locations. It serves a browser
dashboard with real-time status via WebSocket.

## Request Flow

```
Browser / LRC
     │
     ▼
main.py  (FastAPI app, middleware, lifespan)
     │
     ├── app/routes/cameras.py    POST /camera/control
     │        │
     │        ▼
     │   router.py  (translates generic command → protocol string)
     │        │
     │        ├── controllers/panasonic_controller.py  (CommandTranslator)
     │        └── app/cameras/panasonic.py             (CameraDriver.send_command)
     │
     ├── app/routes/system.py     POST /sync_time
     │        └── app/cameras/<driver>.sync_time(ip, user, pass)
     │
     ├── app/routes/scenes.py     POST /apply_scene_settings etc.
     ├── app/routes/inventory.py  GET/POST /edit_csv, /upload_csv
     └── app/routes/auth.py       POST /login
```

## Module Map

```
main.py                     Entry point. Wires app, middleware, routes, lifespan.

app/
  config.py                 All paths (BASE_DIR, CSV, snapshots, logs),
                            constants (poll intervals, TTLs), and lookup maps
                            (format_hex_map, freq_domain_map).

  state.py                  Singleton in-memory runtime state:
                            location_map, camera_status_cache, camera_info_cache,
                            WebSocket client sets, asyncio locks.
                            All modules read/write the SAME objects here.

  models.py                 Pydantic request/response models (CameraRequest,
                            ControllerCommand).

  log.py                    Logger setup (rotating file + console). Provides
                            log_event() and log_error() which also broadcast
                            to connected WebSocket log clients.

  db.py                     SQLite engine (ccd.db in project root). init_db()
                            creates tables; get_session() returns a Session.

  db_models.py              SQLModel table: Camera. The camera_type column is
                            the key into the driver registry. CAM_TYPE_TO_DRIVER
                            maps raw CSV Cam Type values ("150") to driver keys
                            ("panasonic").

  cameras/
    base.py                 Abstract base classes: CameraDriver, CommandTranslator.
                            Every new camera type implements CameraDriver.
    panasonic.py            PanasonicDriver: ping, send_command, get_info,
                            get_snapshot, sync_time. All Panasonic HTTP protocol
                            knowledge lives here.
    __init__.py             Driver registry. get_driver("panasonic") returns the
                            singleton PanasonicDriver instance.

  services/
    status.py               Periodic polling loop. Calls driver.ping() for each
                            camera every 10 s. Manages status/failure caches.
                            Broadcasts changes over WebSocket.
    snapshot.py             Calls driver.get_snapshot(), saves JPEG to snapshots/.
    inventory.py            CSV ↔ DB sync. import_csv_to_db(), load_from_db()
                            (rebuilds location_map), export_db_to_csv(),
                            scene file download/upload helpers.

  routes/
    cameras.py              GET /, /locations, /camera_status, /snapshot/{ip},
                            POST /camera/control, WS /ws/status, WS /ws/logs.
    scenes.py               POST /apply_scene_settings, /send_scene,
                            /copy_scenes, /upload_scene.
    inventory.py            GET/POST /edit_csv, /upload_csv, GET /get_csv.
    system.py               POST /sync_time, /update_camera_frequency,
                            /apply_camera_format. GET /view_log, /download_log.
    auth.py                 POST /login (session cookie auth).

controllers/
  panasonic_controller.py   CommandTranslator for Panasonic. Converts a generic
                            command dict (type/action/value) into a protocol
                            string that PanasonicDriver.send_command() accepts.

router.py                   Route dispatcher. Looks up translator + driver by
                            name, calls translator.translate() → driver.send_command().

static/                     Plain HTML + Tailwind CSS frontend. No build step.
  index.html                Main dashboard (camera grid, status dots, snapshots).
  settings.html             Scene settings, time sync, format change.
  edit.html                 In-browser CSV editor.
  ws.js                     WebSocket client (status + log streams).
  theme.js                  Dark mode toggle (localStorage).
```

## Data Flow: Camera Inventory

```
CameraSetup.csv
      │  import_csv_to_db() on startup / CSV upload
      ▼
  ccd.db  (SQLite, Camera table)
      │  load_from_db() rebuilds location_map
      ▼
  state.location_map  (runtime dict, keyed by location name)
      │  read by all routes and services
      ▼
  API responses / WebSocket broadcasts
```

The CSV is kept as the human-editable source of truth. The DB adds typed
columns, upsert semantics, and a stable ID for future foreign keys.

## WebSocket Architecture

Two WebSocket endpoints share a similar pattern:

- `/ws/status` — camera online/offline, latency, format. Broadcast every 10 s
  (or immediately when status changes). On connect, client receives the full
  current snapshot so the page renders without waiting.
- `/ws/logs` — line-by-line log entries. Any call to log_event() / log_error()
  broadcasts to all connected log clients.

Client sets (`state.status_clients`, `state.log_clients`) are plain Python sets.
On WebSocket disconnect the client is `discard()`ed from the set.

## Authentication

Session-based via `starlette.middleware.sessions`. Single admin account; credentials
read from env vars `ADMIN_USERNAME` / `ADMIN_PASSWORD` (defaults: admin / 12345).
Set `SECRET_KEY` env var before deploying — the default is insecure.

## Docker

`docker-compose.yml` uses `network_mode: host` so the container can reach cameras
on the same LAN. Three named volumes mount to `logs/`, `snapshots/`, `scenefiles/`
for persistence across container restarts.
