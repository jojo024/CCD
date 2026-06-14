# CCD Improvement Roadmap

Improvements focused on camera monitoring and operational efficiency at 150+ camera scale.
Each item has a corresponding GitHub issue; see labels `enhancement` + `monitoring`.

---

## A — Webhook / Slack alerts on state change

**Problem:** Camera failures are only visible by watching the dashboard. Nobody gets notified if cameras go dark overnight or during setup.

**Implementation:**
- `app/services/alerts.py` — async `fire_alert(event, ip, camera_data)` that POSTs JSON to all configured webhook URLs
- Webhook URLs stored in `AppSetting` as `alert_webhooks` (newline-separated)
- Triggered inside `async_camera_status` on every `online→offline` and `offline→online` transition
- Payload includes camera number, location, IP, previous state, timestamp
- Compatible with Slack incoming webhooks, Teams connectors, n8n, Make, generic HTTP

**Payload shape:**
```json
{
  "event": "camera_offline",
  "ip": "192.168.1.101",
  "number": "42",
  "location": "Studio A",
  "previous_status": "online",
  "timestamp": "2026-06-14T09:31:00Z"
}
```

---

## B — Adaptive polling for offline cameras

**Problem:** With `FAILURE_THRESHOLD=3` × `POLL_INTERVAL=10s`, a camera must be down 30 seconds before CCD marks it offline. Recovery detection also waits the full 10s TTL. For live broadcast this is too slow.

**Implementation:**
- Second background loop (`fast_recovery_poll`) runs every 2 seconds
- Only polls cameras where `state.failure_counts[ip] > 0` (known-offline)
- Uses `bypass_cache=True` on `_poll_camera` to skip the 10s TTL
- Reduces recovery detection from up to 10s → under 2s
- Online cameras unaffected — normal 10s poll continues

---

## C — Camera state history in the database

**Problem:** `failure_counts` resets on recovery. There is no record of "when did this camera go offline?", "how long was it down?", or "which cameras have the most incidents?".

**Implementation:**
- New `CameraEvent(id, ip, event_type, ts, extra_json)` SQLModel table
- Events written on every state transition: `online`, `offline`, `tally_pgm_on`, `tally_pgm_off`, `tally_pvw_on`, `tally_pvw_off`
- `extra_json` carries latency (for online events) or reason
- `app/routes/monitoring.py` exposes:
  - `GET /api/monitoring/events/{ip}?limit=50` — recent events for one camera
  - `GET /api/monitoring/uptime?period=24h|7d|30d` — uptime % per camera
  - `GET /api/monitoring/most-used?period=7d` — cameras ranked by PGM tally-on time
  - `GET /api/monitoring/worst-cameras?period=24h` — cameras with lowest uptime
  - `GET /api/monitoring/timeline?hours=24` — all events across fleet, newest first

---

## D — WebSocket delta broadcast

**Problem:** Any single camera changing state re-sends all 150+ camera entries to every connected browser. Completely unnecessary bandwidth.

**Implementation:**
- In `async_camera_status`, diff `status_data` against `state.last_sent_status`
- `broadcast_status` takes an optional `delta_only=True` flag; when True sends only changed entries
- New connections still receive full snapshot on connect (already done in `ws_status`)
- Expected payload reduction: 150 entries/cycle → 0–3 entries/cycle in normal operation

---

## E — Dashboard search and filter

**Problem:** With 150+ cameras across multiple locations, finding a specific camera or seeing only offline cameras requires scrolling through every group.

**Implementation (frontend only):**
- Sticky filter bar above the location groups: `All` / `Offline` / `High latency (>100ms)` toggle buttons
- Real-time search input filtering by camera number, name, IP
- Camera rows that don't match are hidden; location groups with no visible cameras collapse automatically
- Filter state persisted to `localStorage`

---

## F — Rotating snapshot grid

**Problem:** Operators monitoring 150+ cameras have no way to quickly see what each camera is actually showing. The snapshot endpoint exists but is manually triggered per-camera.

**Implementation:**
- New page `static/snapshots.html` at `/snapshots`
- Round-robin scheduler: requests `GET /snapshot/{ip}` for 5 cameras at a time, cycling through the full fleet
- Full cycle at 5 cameras/5s = 150 cameras refreshed every ~2.5 minutes
- Grid layout with camera number overlay, tally-aware border colour (red=PGM, green=PVW), click-to-expand
- Cameras without snapshot support (Sony, BMD) show a placeholder

---

## G — Bulk PTZ and scene operations

**Problem:** Sending the same PTZ preset or scene to multiple cameras (e.g., "reset all cameras to home position before the show") requires clicking each camera individually.

**Implementation:**
- Checkboxes on camera rows in the dashboard (select individual or entire location)
- `POST /api/cameras/bulk/command` — body: `{"ips": [...], "controller": "...", "command": {...}}`
- Backend fans out with `asyncio.gather` and returns per-IP success/failure
- "Select all in location" convenience button on each location header
- Apply button with command picker (scene presets, PTZ home, etc.)

---

## H — Health and usage dashboard

**Problem:** No fleet-level view of system health, no historical trending, no way to know which cameras are most critical (most used on-air).

**Implementation (`static/monitoring.html` at `/monitoring`):**

### Fleet stats row
- Cameras online now / total (with %)
- Incidents in last 24h (state changes to offline)
- Mean latency across online cameras
- Total PGM tally-on time today

### Most used cameras table
Ranked by total PGM tally-on time (seconds) over a configurable period (today / 7d / 30d).
Tally-on time derived from `CameraEvent(event_type="tally_pgm_on|off")` pairs in the DB.
Shows: rank, camera number, location, total PGM time, total PVW time, last seen on PGM.

### Worst uptime cameras table
Ranked by lowest uptime % over the selected period.
Derived from `CameraEvent(event_type="online|offline")` — uptime = time_online / total_tracked_time.
Shows: camera number, location, uptime %, incidents (# times went offline), mean downtime per incident, last incident.

### Latency by location
Bar chart (CSS only, no charting library) showing mean and peak latency per location.

### Event timeline
Scrollable log of all camera state changes in the last N hours, newest first.
Colour-coded: red=went offline, green=came back online, amber=tally event.

---

## Implementation order

| Priority | Item | Effort | Value |
|----------|------|--------|-------|
| 1 | D — Delta broadcast | ~30 min | Immediate performance |
| 2 | A — Webhook alerts | ~1 h | Operational safety |
| 3 | C — Event history DB | ~2 h | Enables E, H |
| 4 | B — Adaptive polling | ~1 h | Faster failure detection |
| 5 | E — Dashboard filters | ~2 h | Daily usability |
| 6 | F — Snapshot grid | ~2 h | Operator visibility |
| 7 | G — Bulk operations | ~2 h | Pre-show efficiency |
| 8 | H — Health dashboard | ~3 h | Management reporting |

> **Status:** All A–H items implemented in v1.1.0. GitHub issues #1–#8 closed.

---

## v1.2.0 — Reliability, Security & Protocol Improvements

### 1 — Fix blocking async calls (Medium severity — can freeze event loop)

**Files:** [app/routes/system.py](../app/routes/system.py) (`apply_camera_format`, `update_camera_frequency`), [app/routes/cameras.py](../app/routes/cameras.py) (`update_name`)

`requests.get()` called directly inside `async def` handlers. With 150 cameras × 5s timeout, one call blocks the event loop for minutes — WebSocket updates stop, polling stops.

**Fix:** `await asyncio.to_thread(requests.get, url, auth=auth, timeout=5)` on every `requests.*` call in these handlers. Also migrate to `aiohttp` where already available.

### 2 — sync_time runs sequentially (Low severity)

**File:** [app/routes/system.py](../app/routes/system.py)

Sequential loop over 150 cameras at 3s timeout = 7.5 minutes for a full sync. Should use `asyncio.gather()` like the status poller does.

### 3 — Default credentials not enforced (Medium severity — security)

**Files:** [app/routes/auth.py](../app/routes/auth.py), [main.py](../main.py)

`admin:12345` and `super_secret_key` are live if `.env` is not configured. No startup check warns or refuses.

**Fix:** `RuntimeError` in lifespan if defaults detected, bypassed by `DEV_MODE=true` env var.

### 4 — Tally state not shown on main dashboard

TSL tally data is collected and available in `state.tally_state` but the main dashboard camera cards don't reflect it. Cameras on PGM/PVW should have a coloured left border and optional pip label.

**Fix:** Poll `/api/routing/tally` every 3s in `index.html`, apply `tally-pgm` / `tally-pvw` CSS classes to `.cam-row` elements.

### 5 — No maintenance mode per camera

When a camera is powered down between shows, it fires offline alerts continuously. Need a per-camera "expected offline" flag that suppresses alerts and shows a different indicator.

**Fix:** `maintenance: bool` field on `Camera` model. When True: no alert fired, event still recorded, dashboard shows grey gear icon instead of red dot.

### 6 — CameraEvent table grows forever

No retention policy. At 150 cameras + frequent tally changes, millions of rows accumulate within weeks.

**Fix:** Nightly background task prunes events older than `event_retention_days` AppSetting (default 30). Configurable from routing/settings UI.

### 7 — No Docker health check

`docker-compose.yml` has no `healthcheck:` stanza. Crashed containers stay "running" and nothing restarts them. No `GET /health` endpoint exists.

**Fix:** `GET /health` → `{"status":"ok","cameras":N}`. Docker compose healthcheck using curl.

### 8 — Per-camera BMD bearer token

All BMD cameras share a single `BMD_API_TOKEN` env var. Real deployments need per-device credentials set on each camera's web UI.

**Fix:** Nullable `auth_token: str` on `Camera` model. `BlackmagicDriver._auth_headers(ip)` checks `location_map` for per-camera token first, falls back to env var.

### 9 — Pre-show readiness check

No tool to verify all expected cameras are online before a show starts.

**Fix:** `GET /api/monitoring/readiness` — compares active non-maintenance cameras against `camera_status_cache`. Returns `{"ready": bool, "offline": [...]}`. Button on monitoring dashboard.

### 10 — No Prometheus metrics endpoint

No way to plug into existing Grafana/infrastructure monitoring without custom integration.

**Fix:** `GET /metrics` in Prometheus text format. Gauges: `ccd_cameras_total`, `ccd_cameras_online`, `ccd_cameras_on_pgm`, `ccd_camera_latency_ms{ip,number}`.

### 11 — Tailwind CDN vs local ✅ Already resolved

Old pages used `cdn.tailwindcss.com`. The v1.0.0 UI redesign replaced Tailwind entirely with the custom `app.css` / `tokens.css` system. No CDN dependency remains.

### 12 — SQLite WAL mode not enabled

Default journal mode blocks concurrent reads during writes. Relevant when status service writes events while monitoring API reads.

**Fix:** `PRAGMA journal_mode=WAL` via SQLAlchemy event hook in `app/db.py`.

### 13 — No database backup endpoint

No quick way to take a manual backup before a major change.

**Fix:** `GET /api/system/backup` streams `ccd.db` as a file download.

### 14 — RawPanel / SKAARHOJ integration

SKAARHOJ hardware panels use the RawPanel TCP protocol (port 9923) to send button presses to a server and receive colour/text feedback. CCD should be that server, mapping panel buttons to camera actions.

**Protocol (from documentation/DC_SKAARHOJ_RawPanel.pdf):**
- CCD listens on TCP port 9923
- On connect: client sends `list\n` → CCD replies `ActivePanel=1\n`
- Button press: `HWC#N=Down\n` / `HWC#N=Up\n`
- Encoder: `HWC#N=PPPP\n` (signed pulse count)
- Keep-alive: `ping\n` → `ack\n`
- Colour feedback: `HWC#N=CC\n` (CC = colour code; 0=off, 1=dim, 2=colour, 65535=white)
- Text feedback: `HWCt#N=Title\tLabel\n`

**HWC→action map** stored in `AppSetting` `rawpanel_hwc_map` as JSON:
```json
{"1": {"action": "ptz_home", "ip": "192.168.1.101"},
 "2": {"action": "scene_recall", "value": 1, "ip": "192.168.1.101"}}
```

### 15 — Scheduled actions

No way to automate daily "home all cameras" at end of show or "sync time" at start of day.

**Fix:** Background task checks current time every minute against `AppSetting` keys `schedule_home_hhmm` (e.g. `"23:00"`) and `schedule_synctime_hhmm` (e.g. `"06:00"`). Fires the corresponding bulk action when the time matches.

---

## v1.2.0 Priority table

| # | Item | Effort | Why now |
|---|------|--------|---------|
| 1+2 | Fix blocking async + sync_time concurrency | 45 min | Can freeze mid-show |
| 3 | Default credentials check | 20 min | Security before wider deployment |
| 12 | WAL mode | 5 min | Free win |
| 7 | Docker health check | 15 min | Production reliability |
| 13 | DB backup | 10 min | Ops safety net |
| 6 | Event retention | 20 min | Prevents DB bloat |
| 5 | Maintenance mode | 1.5 h | Stops alert noise |
| 8 | Per-camera BMD token | 1 h | Real deployment requirement |
| 4 | Tally on dashboard | 1 h | Makes TSL work visible |
| 9 | Readiness check | 30 min | Pre-show ops |
| 10 | Prometheus metrics | 1 h | Infra integration |
| 14 | RawPanel server | 2 h | Hardware panel support |
| 15 | Scheduled actions | 1 h | Show automation |

> **Status:** All 15 items implemented in v1.2.0. GitHub issues #9–#22 closed.

---

## v1.3.0 — Performance, Security Hardening & Observability

These items address the remaining bottlenecks identified in the post-v1.2.0 deep-dive analysis. Items 1–3 eliminate the last async gaps; items 4–6 harden security before any wider network exposure; item 7 makes polling smoother at scale.

---

### 1 — Async SQLAlchemy (aiosqlite)

**Problem:** All SQLite access goes through the synchronous `sqlalchemy` engine (`Session(engine)`). During CSV bulk-writes (150 cameras) or frequent event inserts from the monitoring service, this blocks the event loop. Doesn't cause minute-long hangs like the v1.2.0 issues, but does add measurable latency during writes and prevents concurrent reads.

**Files:** [app/db.py](../app/db.py), all route files that import `get_session`

**Implementation:**
- Add `aiosqlite` to `requirements.txt`
- Replace `create_engine("sqlite:///ccd.db")` with `create_async_engine("sqlite+aiosqlite:///ccd.db")`
- Replace `Session` / `get_session()` with `AsyncSession` / `async_session_maker`
- Update all route functions to `async with async_session_maker() as session:` + `await session.execute(...)`
- Keep WAL mode pragma hook — works the same with async engine

**Effort:** ~4 hours  
**Impact:** Event loop never blocked by DB I/O; concurrent requests can run DB queries in parallel.

---

### 2 — aiohttp connection pooling for status polling

**Problem:** `app/services/status.py` creates a new HTTP connection for every camera ping (once every 10 seconds × 150 cameras = 1,500 new connections per poll cycle). A shared `aiohttp.TCPConnector` would reuse connections, cutting handshake overhead and reducing load on camera network switches.

**Files:** [app/services/status.py](../app/services/status.py)

**Implementation:**
- Create a module-level `_connector = aiohttp.TCPConnector(limit=100, limit_per_host=2)` initialised once in the lifespan
- Pass it into a persistent `aiohttp.ClientSession` reused across all polling cycles
- Add `connector.close()` in the shutdown lifespan block
- Stagger polls in batches of 15 cameras with 0.5 s between batches to avoid a 150-camera thundering herd hitting switches simultaneously

**Effort:** ~1 hour  
**Impact:** Fewer TCP handshakes, smoother switch load, slightly faster poll cycles.

---

### 3 — WebSocket parallel broadcasting

**Problem:** `broadcast_log()` in `app/log.py` and `broadcast_status()` in `app/services/status.py` send to clients sequentially. With 50 concurrent dashboards each send awaits the previous. Low severity now; noticeable at 100+ dashboards.

**Files:** [app/log.py](../app/log.py), [app/services/status.py](../app/services/status.py)

**Implementation:**
- Replace `for ws in clients: await ws.send_json(...)` with `await asyncio.gather(*[ws.send_json(payload) for ws in clients.copy()], return_exceptions=True)`
- Collect failed sends from results and discard those clients

**Effort:** ~15 minutes  
**Impact:** Broadcast latency drops from O(clients) to O(1) regardless of connected dashboards.

---

### 4 — CORS restriction

**Problem:** `main.py` registers `CORSMiddleware` with `allow_origins=["*"]`. This allows any website to make authenticated requests to the CCD API from a visitor's browser if they happen to be on the same network. Low risk for an internal tool, but trivial to fix.

**Files:** [main.py](../main.py)

**Implementation:**
- Replace `allow_origins=["*"]` with `allow_origins=settings.allowed_origins` where `ALLOWED_ORIGINS` is a comma-separated env var (default: `http://localhost:5000`)
- Document in `.env.example`

**Effort:** ~15 minutes  
**Impact:** Eliminates cross-origin request risk for browser-based attacks.

---

### 5 — Route authentication

**Problem:** All API endpoints (camera control, inventory edits, BMD record toggle, DB backup) are currently unauthenticated. The login page sets a session cookie but nothing enforces it on the routes. An operator on the same LAN can control any camera or download the DB without logging in.

**Files:** [app/routes/auth.py](../app/routes/auth.py), all route files

**Implementation:**
- Add a `require_auth` dependency in `app/routes/auth.py` that checks the session cookie and raises `HTTP 401` if missing or invalid
- Apply as `Depends(require_auth)` to all sensitive routers: cameras, system, inventory, bmd, routing, monitoring, discovery, health (backup)
- Leave `/health` (liveness), `/metrics` (Prometheus scrape), `/login`, `/logout`, `/ws/status`, `/ws/logs` unauthenticated
- Add a note in `.env.example` that the app should not be exposed to the internet without a reverse proxy or VPN

**Effort:** ~2 hours  
**Impact:** Closes the most significant security gap — unauthenticated API access on a LAN.

---

### 6 — Unified camera state dataclass

**Problem:** Camera runtime state is spread across four independent dicts in `app/state.py`:
- `camera_status_cache` — last ping result and latency
- `camera_info_cache` — model, version, format (refreshed hourly)
- `failure_counts` — consecutive offline pings
- `last_sent_status` — last WS broadcast snapshot for delta detection

These can drift out of sync (e.g. info cache refreshes during a status write). There is no TTL enforcement — stale entries persist indefinitely for cameras removed from inventory.

**Files:** [app/state.py](../app/state.py), [app/services/status.py](../app/services/status.py)

**Implementation:**
```python
@dataclass
class CameraState:
    ip: str
    status: str = "offline"
    latency_ms: int | None = None
    model: str = ""
    version: str = ""
    format_: str = ""
    consecutive_failures: int = 0
    status_ts: float = 0.0   # epoch seconds of last ping
    info_ts: float = 0.0     # epoch seconds of last model fetch

    @property
    def info_stale(self) -> bool:
        return time.time() - self.info_ts > 3600

camera_states: dict[str, CameraState] = {}
```
- Migrate all four dicts to `camera_states[ip]`; remove the old dicts
- Add a cleanup pass after `load_from_db()` to remove entries for IPs no longer in inventory

**Effort:** ~2.5 hours  
**Impact:** Single source of truth, automatic TTL, no stale entries from removed cameras.

---

### 7 — Staggered polling to avoid thundering herd

**Problem:** `periodic_status_update()` fires all 150 camera pings simultaneously. On a managed switch, 150 ARP/ICMP bursts at once can cause queue spikes and brief packet loss, potentially causing false offline readings.

**Files:** [app/services/status.py](../app/services/status.py)

**Implementation:**
- Split cameras into batches of 15
- Insert `await asyncio.sleep(0.5)` between batches inside the poll loop
- Full cycle still completes in ~5 seconds (15 batches × 0.5 s + ping time), well within the 10 s interval
- Only applies to the main poll; `fast_recovery_poll` keeps its current 2 s cadence (only polls known-offline cameras, already a small set)

**Effort:** ~30 minutes  
**Impact:** Eliminates switch queue spikes; reduces false-positive offline readings.

---

### 8 — Parallelise update_camera_frequency with gather()

**Problem:** `update_camera_frequency()` in [app/routes/system.py](../app/routes/system.py) iterates cameras sequentially. Each call to `_get()` uses `asyncio.to_thread()` so the event loop is not blocked, but cameras are still processed one at a time. With 50 cameras needing a domain switch at 5 s timeout each, that is 250 s total.

**Files:** [app/routes/system.py](../app/routes/system.py) — `update_camera_frequency()`

**Implementation:**
- Collect the list of cameras that need a frequency switch (same filter logic as now)
- Extract the HTTP call into an inner `async def _switch(ip)` coroutine reusing the existing `_get()` helper and `HTTPDigestAuth` (do not switch to aiohttp — Panasonic requires Digest auth)
- Replace the `for` loop with `asyncio.gather(*[_switch(ip) for ip in targets])`
- Parse results list to build `rebooting` and log failures

**Effort:** ~20 minutes
**Impact:** 50 cameras: 250 s → 5 s. Event loop stays responsive throughout.

**Note:** Do not use `aiohttp.BasicAuth` as suggested in the external analysis doc — Panasonic cameras require HTTP Digest auth. Keep `HTTPDigestAuth` from the `requests` library via the existing `_get()` wrapper.

---

### 9 — Parallelise apply_camera_format with phased gather()

**Problem:** `apply_camera_format()` in [app/routes/system.py](../app/routes/system.py) processes every camera sequentially. Each camera requires up to four round trips (query, domain switch, format set, recheck) plus a 20 s reboot wait for cameras crossing a frequency domain boundary. With 150 cameras this can take 10+ minutes.

**Files:** [app/routes/system.py](../app/routes/system.py) — `apply_camera_format()`

**Implementation — three phases, each using gather():**

Phase 1 — Query all cameras in parallel:
- `gather()` a `_query(ip)` coroutine for every online unique IP that reads current format hex via `QSA:87`
- Partition results into three buckets: `needs_domain_switch`, `needs_format_only`, `already_correct`

Phase 2 — Domain switches in parallel, then one shared sleep:
- `gather()` `_switch_domain(ip)` for every IP in `needs_domain_switch`
- After gather completes, `await asyncio.sleep(20)` once (not per camera — all cameras reboot in parallel)
- Move successfully switched cameras into `needs_format_only`

Phase 3 — Format set + recheck in parallel:
- `gather()` `_set_format(ip)` for every IP in `needs_format_only` (sends `OSA:87:{hex}`, sleeps 1 s, rechecks)
- Collect updated / already_correct / failed from results

Keep `HTTPDigestAuth` and the existing `_get()` helper throughout. Do not switch to aiohttp.

**Effort:** ~45 minutes
**Impact:** Worst case (all cameras need domain switch): query phase 5 s + sleep 20 s + format phase 5 s = 30 s total, vs current 10+ minutes. Cameras that only need a format set complete in ~10 s.

**Note:** The external analysis doc proposed a "simplified" version that omits the domain-switch logic entirely and uses wrong auth (`aiohttp.BasicAuth`). That implementation would silently skip the reboot wait and fail Digest auth. The phased approach above is required to preserve correct behaviour.

---

## v1.3.0 Priority table

| # | Item | Effort | Status |
|---|------|--------|--------|
| 5 | Route authentication | 2 h | Done — commit 9093540 |
| 4 | CORS restriction | 15 min | Done — commit 9093540 |
| 3 | WebSocket parallel broadcast | 15 min | Done — commit 9093540 |
| 7 | Staggered polling | 30 min | Done — commit 3220ffd |
| 8 | Parallelise update_camera_frequency | 20 min | Done — commit 3220ffd |
| 2 | aiohttp connection pooling | 1 h | Pending |
| 9 | Parallelise apply_camera_format (phased) | 45 min | Pending |
| 6 | Unified camera state dataclass | 2.5 h | Pending |
| 1 | Async SQLAlchemy | 4 h | Pending |
