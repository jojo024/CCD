# Architecture Overview

## Project Structure

```
main.py                  Entry point — app factory, lifespan, middleware registration
router.py                Command dispatcher: translates + routes camera commands
app/
  config.py              All paths, constants, format/frequency maps
  state.py               Shared in-memory runtime state (caches, locks, WS sets)
  models.py              Pydantic request/response models
  log.py                 Logger setup, log_event/log_error, WS log broadcast
  db.py                  SQLite engine and session helper
  db_models.py           SQLModel Camera table definition + CAM_TYPE_TO_DRIVER map
  cameras/
    base.py              Abstract CameraDriver + CommandTranslator interfaces
    panasonic.py         Panasonic PTZ driver (AW-UE150 / UE70 / HE130 / HR140)
    __init__.py          Driver registry — get_driver(camera_type) -> CameraDriver
  controllers/
    panasonic_controller.py  Translates generic commands to Panasonic protocol strings
  services/
    status.py            Camera polling loop, ping, model info fetch, WS broadcast
    snapshot.py          JPEG snapshot download via driver
    inventory.py         CSV import, SQLite sync, location_map population
  routes/
    auth.py              POST /login
    cameras.py           Camera control, status, WebSocket endpoints
    scenes.py            Scene apply / send / copy / upload
    inventory.py         CSV upload/download, in-browser edit
    system.py            Time sync, format change, log management
static/                  HTML/JS/CSS frontend (no build step, Tailwind via CDN)
documentation/           Vendor protocol PDFs
CameraSetup.csv          Camera inventory source file (imported into DB on startup)
ccd.db                   SQLite database (gitignored — generated at runtime)
```

---

## Request Lifecycle

### REST request
```
Browser / client
  -> FastAPI router (main.py include_router)
  -> app/routes/<module>.py  handler
  -> app/services/<module>.py  business logic
  -> app/cameras/<driver>.py   camera HTTP
  -> Camera on network
```

### Camera control command
```
POST /camera/control  {ip, controller, camera, command}
  -> app/routes/cameras.py :: camera_control()
  -> router.py :: route_command()
      -> controllers/panasonic_controller.py :: translate()  ->  "#APC80008000"
      -> app/cameras/panasonic.py :: send_command()          ->  HTTP GET to camera
```

### Status polling (background, every 10 s)
```
services/status.py :: periodic_status_update()
  -> async_camera_status()
      -> _poll_camera(ip, camera_type) x N cameras (concurrent asyncio.gather)
          -> get_driver(camera_type).ping(ip)
      -> broadcast_status()  ->  WebSocket /ws/status  ->  all dashboards
```

---

## State and Caching

All shared runtime state lives in `app/state.py`. No other module holds authoritative copies.

| Object | Type | Purpose |
|---|---|---|
| `location_map` | `dict[str, list[dict]]` | Camera inventory keyed by location. Rebuilt from DB on startup and after CSV edits. |
| `camera_status_cache` | `dict[str, {status, latency}]` | Last known online/offline per IP. Short TTL (10 s). |
| `camera_info_cache` | `dict[str, {model, title, version, format, timestamp}]` | Model/version info per IP. Long TTL (1 hour). |
| `status_clients` | `set[WebSocket]` | Connected dashboards receiving status broadcasts. |
| `log_clients` | `set[WebSocket]` | Connected dashboards receiving live log lines. |
| `failure_counts` | `dict[str, int]` | Consecutive ping failures per IP. Camera marked offline after >= 3. |

---

## Database

SQLite file at `ccd.db` (project root). Managed via SQLModel (SQLAlchemy + Pydantic).

**Startup sequence:**
1. `init_db()` — creates tables if missing
2. `import_csv_to_db()` — upserts all rows from `CameraSetup.csv` into `camera` table
3. `load_from_db()` — rebuilds `state.location_map` from DB

The **CSV file is the import format**. The **DB is the source of truth** at runtime.
`get_csv` exports the current DB state back to CSV format on demand.

---

## Camera Driver System

Each camera brand has a driver in `app/cameras/` that implements `CameraDriver`:

| Method | Purpose |
|---|---|
| `ping(ip)` | Check reachability, return `(online, latency_ms)` |
| `send_command(ip, cmd)` | Send a pre-built protocol string, return result dict |
| `get_info(ip)` | Fetch model, title, firmware version, video format |
| `get_snapshot(ip)` | Return raw JPEG bytes |
| `sync_time(ip, user, pw)` | Set camera clock to system time, return success bool |

The driver registry in `app/cameras/__init__.py` maps the `camera_type` DB field to a driver instance. Adding a new camera type means: implement the interface, register the instance, map the CSV type identifier.

See `docs/adding-camera-types.md` for the step-by-step guide.

---

## WebSocket Endpoints

| Endpoint | Payload | Trigger |
|---|---|---|
| `/ws/status` | `{type: "status", data: {ip: {...}}}` | Every poll cycle when any camera changes |
| `/ws/logs` | Plain text log line | Every `log_event()` / `log_error()` call |

New connections receive an immediate full status snapshot so the UI does not wait up to 10 s for the first update.

---

## LRC Integration

`routers/LRC.py` listens on a TCP socket for Panasonic LRC (Live Routing Control) messages. On a `ROUTE` message it maps destination/source IDs — stored in CSV columns `SDNO_DESTINATION_ID` and `ROUTER ID` — to a camera IP and calls `route_command()` directly.

The LRC listener runs as an async background task started from `routers/lrc_runner.py`.
