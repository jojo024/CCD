# Feature Reference

Complete reference for all CCD features. Each section covers what works, how to use it,
and any relevant limitations.

---

## Camera Monitoring

### Real-time status polling
- All cameras are pinged every **10 seconds** via their driver's `ping()` method
- A camera is marked **offline** after 3 consecutive failures (configurable in `app/config.py` via `FAILURE_THRESHOLD`)
- Status changes are logged (`CAMERA_STATUS_CHANGE`) and broadcast over WebSocket immediately
- New dashboard connections receive a full status snapshot instantly — no waiting for the next poll cycle

### Status indicators
Each camera dot on the dashboard uses a 5-tier colour system based on round-trip latency:

| Colour | Threshold | Meaning |
|---|---|---|
| Green | < 20 ms | Excellent |
| Light yellow | < 50 ms | Good |
| Yellow | < 100 ms | Moderate |
| Orange | < 200 ms | Slow |
| Red | ≥ 200 ms or offline | Poor / Offline |

### Camera model and firmware info
- Model, title, firmware version, and current video format are fetched once per camera on startup and cached for **1 hour**
- Cache is cleared and refreshed automatically after any format change (`apply_camera_format`)
- Manual refresh: `GET /update_models`

---

## Camera Control

### PTZ and settings commands
- `POST /camera/control` — send any command to a specific camera
- Request body: `{ip, controller, camera, command: {type, action, value}}`
- The `controller` field selects the translator; `camera` field selects the driver
- Supported command types depend on camera: `move` (pan/tilt/zoom/focus), `color`, `exposure`, `preset`, `transport`

### Snapshot preview
- `GET /snapshot/{ip}` — download a JPEG snapshot from any camera
- Panasonic: extracts the first frame from the camera's MJPEG stream
- Sony FR7 / Blackmagic: returns 503 (no snapshot endpoint in their protocols)
- Snapshots are saved to `snapshots/` and overwritten on each request
- Used by the dashboard preview modal (click a camera dot)

---

## Scene Management

### Apply scene settings
- `POST /apply_scene_settings` — push a full set of image parameters to all online cameras
- Applies to all cameras in `location_map` concurrently (aiohttp, not blocking)
- Default command set: iris mode, shutter, gain, ND filter, WB mode, colour temp, detail, gamma, DRS, etc.
- Custom command lists can be sent from the UI via the `commands` field
- Always activates the scene slot (`XSF:N`) at the end
- Skips offline cameras and reports partial/full success

### Send scene slot
- `POST /send_scene` — activate a scene slot on specific target cameras
- Body: `{scene_file: N, targets: [ip, ...]}`

### Copy scene files from camera
- `POST /copy_scenes` — download all 4 scene files from a single camera
- Saves as `scenefiles/<model>_CSettingScene<N>.cs<N>`
- Requires camera credentials

### Upload scene files to cameras
- `POST /upload_scene` — push a scene file to multiple cameras
- Body: `{username, password, scene_file: "filename.cs1", targets: [ip, ...]}`
- Scene files must already exist in `scenefiles/`

---

## Video Format Management

### Apply camera format
- `POST /apply_camera_format` — change video format on all online cameras
- Handles frequency domain switching automatically (waits 20 s for camera reboot if domain changes)
- Re-verifies the format after setting to confirm success
- Reports updated / already_correct / failed per camera
- Supported formats: 720p, 1080i/p, 2160p in various frame rates (see `app/config.py`)

### Update camera frequency
- `POST /update_camera_frequency` — switch only the frequency domain (59.94 / 50 / 24)
- Faster than `apply_camera_format` — use when only the domain needs to change

---

## Time Synchronisation

- `POST /sync_time` — synchronise all online cameras to the server's system clock
- Requires camera credentials (username/password)
- Per-camera behaviour depends on driver:
  - **Panasonic:** auto-detects model, uses appropriate CGI endpoint
  - **Sony FR7:** `POST /command/datetime.cgi` with weekday-encoded time string
  - **Blackmagic:** not supported (always fails gracefully)
- Timezone is derived from the server's UTC offset: `(offset_minutes // 30) + 24`
- Results returned as `{synced: [...], failed: [...]}` with HTTP 207 if partial

---

## Camera Inventory

### CSV import
- `CameraSetup.csv` is the source file (editable by operators)
- On startup: CSV is upserted into SQLite DB, then `location_map` is rebuilt
- Columns used: `URL` (ip/hostname), `CAM NUMBER`, `LOCATION`, `NAME`, `Cam Type`, `Colour`, `Status`
- `Cam Type` is mapped to a driver key via `CAM_TYPE_TO_DRIVER` in `app/db_models.py`

### CSV upload
- `POST /upload_csv` — replace the CSV file and re-import immediately
- Accepts multipart form upload; file must have `.csv` extension

### In-browser CSV editor
- `GET /edit_csv` — serve the editor UI
- `POST /edit_csv` — save edited rows, re-import to DB, rebuild location_map
- Supports add/delete rows, inline cell editing, context menu, column resize

### CSV export
- `GET /get_csv` — download current inventory as CSV (exported from DB, not raw file)

---

## System Logging

### Log file
- Rotating log at `logs/system.log` (1 MB, 3 backups)
- Format: `[timestamp] [LEVEL] ISO-datetime | ACTION | details`
- All camera state changes, command sends, scene applies, format changes, and errors are logged

### Live log stream
- WebSocket `/ws/logs` — every `log_event()` / `log_error()` call is broadcast in real time
- The dashboard's "Live System Logs" textarea receives these via WebSocket

### Log management
- `GET /view_log` — view log in browser
- `GET /download_log` — download `system.log`
- `POST /clear_log` — truncate log file

---

## Authentication

- `POST /login` — session-based login; credentials set via `ADMIN_USERNAME` / `ADMIN_PASSWORD` env vars
- Default credentials: `admin` / `12345` — **change before production deployment**
- Camera credentials (for digest-auth operations like time sync, scene copy) are stored in `localStorage` on the client and sent per-request — they are never stored server-side

---

## LRC Integration

- TCP socket listener for Panasonic LRC (Live Routing Control) protocol
- Listens on `LRC_HOST:LRC_PORT` (env vars, default `192.168.102.250:40001`)
- Maps `ROUTE DEST=N SOURCE=M` messages to camera IPs via CSV columns `SDNO_DESTINATION_ID` and `ROUTER ID`
- On match, calls `route_command()` to send the configured scene/preset to the target camera
- Reconnects automatically after disconnect (5 s delay)
- **Currently inactive:** the production CSV does not have the required LRC columns

---

## Frontend

### Dashboard (`/`)
- Camera dots grouped by location, colour-coded by status/latency
- Click a dot to open a snapshot preview modal
- Locations are collapsible and reorderable (order persisted in `localStorage`)
- Live system log textarea at the bottom (WebSocket feed)

### Heatmap (`/heatmap`)
- Full-page grid view of all cameras as coloured tiles
- Toggle between grid (tiles) and compact (list) layout
- Camera tile colour matches the dashboard dot colours

### Camera Settings (`/camera_settings`)
- Select video format and apply across all cameras
- Format mismatch detection (highlights cameras not on the selected format)
- Sync time, copy scenes, access scene settings

### CSV Editor (`/edit_csv`)
- Table-based spreadsheet editor for the camera inventory
- Right-click context menu for add/delete row
- Save writes directly to DB and rebuilds `location_map`

### Dark mode
- Toggle available on all four pages (🌙 / ☀️ button)
- Preference stored in `localStorage` and restored on page load
- All pages have FOUC prevention (dark class applied before first render)
