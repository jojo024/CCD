# Architecture Overview

## Project Structure

```
main.py                  Entry point — app factory, lifespan, middleware registration
command_dispatcher.py    Camera command dispatcher: translates + routes commands to drivers
app/
  config.py              All paths, constants, format/frequency maps
  state.py               Shared in-memory runtime state (caches, locks, WS sets)
  models.py              Pydantic request/response models
  log.py                 Logger setup, log_event/log_error, WS log broadcast
  db.py                  SQLite engine and session helper
  db_models.py           SQLModel Camera + AppSetting tables; CAM_TYPE_TO_DRIVER map
  cameras/
    base.py              Abstract CameraDriver + CommandTranslator interfaces
    panasonic.py         Panasonic PTZ driver (AW-UE150 / UE70 / HE130 / HR140)
    sony.py              Sony FR7 driver
    blackmagic.py        Blackmagic Studio Camera Micro driver (+ get_extended_info, set_recording)
    __init__.py          Driver registry — get_driver(camera_type) -> CameraDriver
  controllers/
    panasonic_controller.py   Translates generic commands to Panasonic protocol strings
    sony_controller.py        Translates generic commands to Sony CGI JSON strings
    blackmagic_controller.py  Translates generic commands to BMD REST JSON strings
  services/
    status.py            Camera polling loop, ping, model info fetch, WS broadcast
    snapshot.py          JPEG snapshot download via driver
    inventory.py         CSV import, SQLite sync, location_map population
    technitium.py        Technitium DNS REST client (DHCP leases, A record write/delete)
    discovery.py         3-strategy scanner (mDNS / Technitium DHCP / CIDR) + pending queue
  routes/
    auth.py              POST /login, /logout
    cameras.py           Camera control, status, WebSocket endpoints
    scenes.py            Scene apply / send / copy / upload
    inventory.py         CSV upload/download, in-browser edit, camera CRUD API
    system.py            Time sync, format change, log management
    discovery.py         /api/discovery/* — settings, scan, pending, approve, dismiss
    bmd.py               /api/bmd/{ip}/extended, /api/bmd/{ip}/record
static/
  css/tokens.css         CSS custom properties (design tokens, light + dark)
  theme.js               Dark mode setup + toggle (exported, used by all pages)
  ws.js                  WebSocket connection helper
  dot-utils.js           Latency colour helper (getDotColor) — 5-tier system
  index.html             Main dashboard
  settings.html          Format / time sync / scene settings
  edit.html              In-browser camera inventory editor
  heatmap.html           Full-page camera status grid
  scene_settings.html    Scene definition editor
  discovery.html         Discovery config + pending camera approval UI
documentation/           Vendor protocol PDFs
CameraSetup.csv          Seed data — imported into DB on first run only
ccd.db                   SQLite database (gitignored — persisted via Docker volume)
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
  -> command_dispatcher.py :: route_command()
      -> controllers/<type>_controller.py :: translate()  ->  protocol string
      -> app/cameras/<type>.py :: send_command()          ->  HTTP to camera
```

Example — Panasonic pan command:
```
translate({type:"move", action:"pan", value:80})  ->  "#P80"
PanasonicDriver.send_command(ip, "#P80")          ->  GET /cgi-bin/aw_ptz?cmd=%23P80
```

Example — BMD zoom command:
```
translate({type:"move", action:"zoom", value:50})  ->  '{"method":"PUT","path":"/control/api/v1/lens/zoom","body":{"normalised":0.5}}'
BlackmagicDriver.send_command(ip, ...)             ->  PUT /control/api/v1/lens/zoom  {"normalised":0.5}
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
| `location_map` | `dict[str, list[dict]]` | Camera inventory keyed by location. Rebuilt from DB on startup and after CSV edits. Entries include `camera_type`. |
| `camera_status_cache` | `dict[str, {status, latency}]` | Last known online/offline per IP. Short TTL (10 s). |
| `camera_info_cache` | `dict[str, {model, title, version, format, timestamp}]` | Model/version info per IP. Long TTL (1 hour). |
| `status_clients` | `set[WebSocket]` | Connected dashboards receiving status broadcasts. |
| `log_clients` | `set[WebSocket]` | Connected dashboards receiving live log lines. |
| `failure_counts` | `dict[str, int]` | Consecutive ping failures per IP. Camera marked offline after >= 3. |

---

## Database

SQLite file at `ccd.db` (project root). Managed via SQLModel (SQLAlchemy + Pydantic).

**Startup sequence:**
1. `init_db()` — creates tables if missing (idempotent)
2. If `camera` table is empty → `import_csv_to_db()` seeds from `CameraSetup.csv` (first run only)
3. `load_from_db()` — rebuilds `state.location_map` from DB

The **DB is the source of truth**. After first run, edits go through the Inventory UI or `POST /api/cameras` directly. The CSV file is an import/export convenience format only.
`GET /get_csv` exports the current DB state back to CSV on demand.

**AppSetting table** stores key-value configuration for the discovery system (Technitium URL/token/zone, mDNS settings, IP ranges). Persisted across restarts.

**Camera table key columns:**

| Column | Source | Purpose |
|---|---|---|
| `ip` | CSV `URL` or discovery | Hostname/IP used for all camera HTTP calls |
| `number` | CSV `CAM NUMBER` | Display number in dashboard |
| `location` | CSV `LOCATION` | Groups cameras in the UI |
| `camera_type` | Derived from `Cam Type` via `CAM_TYPE_TO_DRIVER` | Selects which driver to use |
| `lrc_destination_id` | CSV `SDNO_DESTINATION_ID` | LRC routing (optional) |
| `model`, `title`, `version`, `fmt` | Live from camera | Cached by status service |

**AppSetting table key-value pairs:**

| Key | Purpose |
|---|---|
| `technitium_url` | Base URL of Technitium DNS server |
| `technitium_token` | API token for Technitium |
| `technitium_zone` | DNS zone for A record writes (e.g. `ccd.local`) |
| `mdns_enabled` | Whether mDNS scan is active (`"true"/"false"`) |
| `mdns_service_type` | mDNS service type to browse (default `_http._tcp.local.`) |
| `ip_ranges` | Comma-separated CIDRs for IP range scan fallback |

---

## Camera Driver System

Each camera brand has a driver in `app/cameras/` implementing `CameraDriver`:

| Method | Panasonic | Sony FR7 | Blackmagic |
|---|---|---|---|
| `ping` | GET `/` (root) | GET `/command/inquiry.cgi?inq=system` | GET `/control/api/v1/system` |
| `send_command` | CGI GET `/cgi-bin/aw_cam` or `aw_ptz` | CGI GET via JSON-encoded path+params | REST PUT/GET via JSON-encoded method+path+body |
| `get_info` | `camdata.html` + `inquiry.cgi` + `QSV` | `inquiry.cgi?inq=system|network` | `/control/api/v1/system` + `/video` |
| `get_snapshot` | MJPEG stream extraction | Not supported (returns None) | Not supported (returns None) |
| `sync_time` | POST `/cgi-bin/date_time` or `set_basic` (model-dependent) | POST `/command/datetime.cgi` | Not supported (v1 API has no clock endpoint) |

Command string formats by driver type:
- **Panasonic:** raw protocol string e.g. `ORS:0` or `#APC80008000`
- **Sony:** JSON `{"path": "/command/ptzf.cgi", "params": {"pan": "80"}}`
- **Blackmagic:** JSON `{"method": "PUT", "path": "/control/api/v1/lens/zoom", "body": {"normalised": 0.5}}`

---

## Frontend Design System

All four pages share a consistent styling foundation:

- **`static/css/tokens.css`** — 20 CSS custom properties for light/dark mode: backgrounds, text, borders, status colours, 5-tier latency colours, button colours
- **`static/theme.js`** — exports `setupDarkMode()` and `toggleDarkMode()`; all pages import these rather than duplicating the logic
- **`static/dot-utils.js`** — exports `getDotColor(status, latency)` returning a Tailwind class for the 5-tier latency system

Latency colour tiers (standardised across all pages):

| Threshold | Tailwind class | Token |
|---|---|---|
| < 20 ms | `bg-green-500` | `--latency-excellent` |
| < 50 ms | `bg-yellow-200` | `--latency-good` |
| < 100 ms | `bg-yellow-400` | `--latency-ok` |
| < 200 ms | `bg-orange-400` | `--latency-slow` |
| >= 200 ms | `bg-red-500` | `--latency-bad` |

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

> **Note:** The current `CameraSetup.csv` does not include the LRC columns, so the listener loads an empty map and routing is inactive. See `docs/known-issues.md`.
