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
