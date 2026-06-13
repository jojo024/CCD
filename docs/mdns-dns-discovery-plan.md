# mDNS Discovery & Technitium DNS Sync — Implementation Plan

**Status:** Planning  
**Target cameras:** Blackmagic Studio Camera Micro 4K G2, Sony FR7  
**Last updated:** 2026-06-13

---

## Overview

Cameras like the BMD Studio Camera Micro 4K G2 and Sony FR7 do not reliably register
their hostnames with a DHCP server. They use **mDNS (Bonjour/Zeroconf)** to announce
themselves on the local network segment. This plan covers:

1. Discovering these cameras — on both L2 (same segment, mDNS works) and L3 (routed, mDNS
   doesn't cross routers) networks
2. Syncing discovered hostname ↔ IP mappings into Technitium DNS zones
3. Probing each discovered camera to identify its type and populate live data
4. Showing recording state, lens, drive, and firmware data in the frontend
5. BMD-specific: start/stop record button, drive state indicator while recording
6. All configuration (Technitium URL, API key, DNS zone) editable from the frontend settings

---

## Open Questions — Must Confirm Before Implementation

### Q1 — Technitium DHCP
Does your Technitium instance also run the **built-in DHCP server**, or does DHCP come
from a separate device (router, Mikrotik, etc.)? This determines whether we can enumerate
all network clients by querying Technitium's DHCP lease table.

- **If Technitium serves DHCP:** We query `/api/dhcp/scopes/list` and
  `/api/dhcp/leases/list` to enumerate all devices on L3 networks — no need for IP range
  scanning.
- **If DHCP is elsewhere:** We need configurable IP ranges for L3 probing (see Strategy 3
  below).

### Q2 — mDNS service types (needs physical probing)
The exact mDNS service types for BMD and FR7 were not confirmed in documentation.
Before implementing the mDNS scanner, run the following on a machine on the same network
segment as the cameras:

**macOS:**
```bash
dns-sd -B _services._dns-sd._udp local   # lists all service types on the segment
dns-sd -B _http._tcp local               # list all HTTP services
dns-sd -B _blackmagic._tcp local         # test if BMD uses this type
```

**Linux:**
```bash
avahi-browse -a                          # all services
avahi-browse _http._tcp                  # HTTP services only
```

**Windows:**
```
dns-sd -B _services._dns-sd._udp local
```

From research, the **best-guess service types** are:
- BMD: `_http._tcp` (cameras serve a REST API on port 80) — *needs confirmation*
- Sony FR7: `_http._tcp` or `_sony-ind-ctrl._tcp` — *needs confirmation*

The mDNS scanner will be configurable so service types can be changed without code edits.

---

## Discovery Strategies

The system uses **three layered strategies** so it works in both L2 and L3 environments.
Each runs in parallel during a scan.

```
┌─────────────────────────────────────────────────────────┐
│                    Discovery Scan                       │
│                                                         │
│  Strategy 1: mDNS (L2 only)                           │
│  zeroconf scan → hostname + IP from .local announce    │
│                                                         │
│  Strategy 2: Technitium DHCP leases (L3, optional)    │
│  /api/dhcp/leases/list → IP list → probe each         │
│                                                         │
│  Strategy 3: IP range scan (L3 fallback)               │
│  Configured CIDR ranges → probe each IP               │
│                                                         │
│  All three feed into ──► Camera Prober                 │
│    Given an IP: try each driver's probe endpoints      │
│    → identify camera type, model, firmware             │
│                                                         │
│  Prober results ────────► Pending Discovery Queue      │
│    (new cameras, IP-changed cameras, DNS-mismatched)   │
│                                                         │
│  User approves ──────────► Technitium DNS Sync        │
│    Add/update A record in configured zone              │
│    → Camera.ip updated in DB → location_map rebuilt   │
└─────────────────────────────────────────────────────────┘
```

---

## Component Architecture

### New files

```
app/
  services/
    mdns.py            — mDNS scanner (zeroconf)
    technitium.py      — Technitium DNS REST client
    probe.py           — Camera type identification by IP
    discovery.py       — Orchestrates all three strategies + scheduling
  routes/
    discovery.py       — API endpoints for scan, approve, dismiss
  db_models.py         — Add DiscoveredCamera table + AppSettings table
static/
  discovery.html       — Discovery review UI (pending cameras, approve/dismiss)
  (settings.html)      — Add Technitium config section to existing page
```

---

## Database Changes

### New table: `DiscoveredCamera`
Holds cameras found during a scan but not yet approved into the main inventory.

```python
class DiscoveredCamera(SQLModel, table=True):
    id:            Optional[int] = Field(default=None, primary_key=True)
    ip:            str                      # discovered IP
    mdns_hostname: str = ""                 # e.g. "Blackmagic-Studio-Camera-Micro-4K-G2"
    fqdn:          str = ""                 # e.g. "bmd-studio.camera.ukfly02.nepgroup.io"
    camera_type:   str = ""                 # "blackmagic" | "sony" | "panasonic"
    model:         str = ""                 # e.g. "Blackmagic Studio Camera Micro 4K G2"
    firmware:      str = ""
    source:        str = ""                 # "mdns" | "dhcp" | "ipscan"
    state:         str = "pending"          # "pending" | "dismissed"
    dns_synced:    bool = False
    existing_cam_id: Optional[int] = None  # set if this is a known camera with changed IP
    first_seen:    datetime = Field(default_factory=datetime.utcnow)
    last_seen:     datetime = Field(default_factory=datetime.utcnow)
```

### New table: `AppSettings`
Key-value store for all configurable settings. Frontend settings page reads/writes this.

```python
class AppSetting(SQLModel, table=True):
    key:   str = Field(primary_key=True)
    value: str = ""
```

Default settings seeded on first run:

| Key | Default | Description |
|---|---|---|
| `technitium_url` | `http://localhost:5380` | Technitium server base URL |
| `technitium_token` | `` | API bearer token |
| `dns_zone` | `camera.ukfly02.nepgroup.io` | Zone to add/update A records in |
| `dns_ttl` | `300` | TTL for auto-created records (seconds) |
| `mdns_service_types` | `_http._tcp,_blackmagic._tcp` | Comma-separated types to scan |
| `mdns_scan_timeout` | `10` | Seconds to listen per mDNS scan |
| `discovery_interval_seconds` | `300` | Background scan interval |
| `ip_scan_ranges` | `` | Comma-separated CIDRs for range scan e.g. `192.168.1.0/24` |
| `use_technitium_dhcp` | `false` | Enable DHCP lease enumeration |

### Changes to `Camera` table
Add `mdns_hostname` field to track the `.local` name separately from the DNS FQDN:

```python
mdns_hostname: str = ""   # e.g. "Blackmagic-Studio-Camera-Micro-4K-G2"
dns_synced:    bool = False
last_ip_change: Optional[datetime] = None
```

---

## Technitium DNS Client (`app/services/technitium.py`)

### Authentication
Technitium uses a Bearer token passed either as:
- `Authorization: Bearer <token>` header, OR
- `token=<token>` query parameter

### Key endpoints used

| Operation | Method | Path |
|---|---|---|
| Add / update A record | POST | `/api/zones/records/add` |
| Delete A record | POST | `/api/zones/records/delete` |
| Get zone records | GET | `/api/zones/records/get?domain=<zone>` |
| List DHCP scopes | GET | `/api/dhcp/scopes/list` |
| List DHCP leases | GET | `/api/dhcp/leases/list?name=<scope>` |
| Health check | GET | `/api/user/session/get` |

### Add / update A record payload
```
POST /api/zones/records/add
  domain=bmd-studio.camera.ukfly02.nepgroup.io
  zone=camera.ukfly02.nepgroup.io
  type=A
  ipAddress=192.168.1.50
  ttl=300
  overwrite=true        ← this makes it an upsert
Authorization: Bearer <token>
```

Response:
```json
{ "status": "ok", "response": { "addedRecord": { "name": "...", "type": "A", ... } } }
```

### Interface

```python
class TechnitiumClient:
    async def health_check(self) -> bool
    async def upsert_a_record(self, hostname: str, ip: str) -> bool
    async def delete_a_record(self, hostname: str) -> bool
    async def list_dhcp_leases(self, scope: str | None = None) -> list[dict]
    async def get_zone_records(self, zone: str) -> list[dict]
```

---

## mDNS Scanner (`app/services/mdns.py`)

Uses the `zeroconf` Python library.

```python
@dataclass
class DiscoveredDevice:
    ip: str
    mdns_hostname: str     # without .local
    service_type: str
    port: int
    txt_records: dict

async def scan_mdns(
    service_types: list[str],
    timeout_seconds: int = 10,
) -> list[DiscoveredDevice]:
    ...
```

**Note for L3:** If cameras are on a different subnet, mDNS packets will not reach the
CCD server. In that case, use the DHCP lease or IP range scan strategies instead.
Docker `network_mode: host` is required for mDNS to work at all (already set in
`docker-compose.yml`).

---

## Camera Prober (`app/services/probe.py`)

Given an IP address (from any discovery source), tries each driver in turn to identify
the camera type:

```python
async def probe_camera(ip: str) -> ProbeResult | None:
    """
    Try each driver's identification endpoint.
    Returns None if nothing responds.
    """
    # 1. Try BMD REST API
    # 2. Try Sony inquiry.cgi
    # 3. Try Panasonic camdata.html
```

Detection endpoints:

| Type | Endpoint | Identifies as |
|---|---|---|
| Blackmagic | `GET /control/api/v1/system` → `{"deviceName": "...", ...}` | `blackmagic` |
| Sony FR7 | `GET /command/inquiry.cgi?inq=system` → `ModelName=FR-7` | `sony` |
| Panasonic UE150 | `GET /live/camdata.html` → `OID:AW-UE150` | `panasonic` |
| Panasonic HE130 | same | `panasonic` |

**Model → image mapping** (add new entries here for each new model):
```python
MODEL_IMAGE_MAP = {
    "blackmagic studio camera micro 4k g2": "BMD-MICRO-4K-G2.png",
    "fr-7":                                 "FR7.png",
    "aw-ue150":                             "AW-UE150.png",
    "aw-ue70":                              "AW-UE70.png",
    "aw-he130":                             "AW-HE130.png",
}
```

---

## Discovery Orchestrator (`app/services/discovery.py`)

Combines all three strategies, deduplicates by IP, then probes each discovered IP.
Runs on a schedule and on manual trigger.

```python
async def run_discovery_scan() -> ScanResult:
    """
    1. mDNS scan (zeroconf)
    2. Technitium DHCP lease scan (if enabled)
    3. IP range scan (if ranges configured)
    4. Deduplicate by IP
    5. Probe each IP → camera type identification
    6. Compare against DB:
       - New IP not in Camera table → add to DiscoveredCamera (state=pending)
       - Known camera IP changed → add to DiscoveredCamera (existing_cam_id set, state=pending)
       - Already pending → update last_seen timestamp
       - Already in Camera table with matching IP → skip
    7. If any existing cameras changed IP → push WS notification to frontend
    """
```

**Scheduling:** Runs every `discovery_interval_seconds` (default 300 s = 5 min).
Manual trigger via `POST /api/discovery/scan`.

---

## New API Endpoints (`app/routes/discovery.py`)

| Method | Path | Description |
|---|---|---|
| POST | `/api/discovery/scan` | Trigger an immediate scan |
| GET | `/api/discovery/pending` | List all pending discovered cameras |
| POST | `/api/discovery/approve/{id}` | Approve: add to inventory + sync DNS |
| POST | `/api/discovery/dismiss/{id}` | Dismiss without adding |
| GET | `/api/settings` | Read all AppSettings |
| POST | `/api/settings` | Update one or more AppSettings |

### Approve workflow (POST /api/discovery/approve/{id})
```
1. Load DiscoveredCamera row
2. Build DNS hostname:
   - If new: slug(mdns_hostname) + "." + dns_zone
   - If IP change: keep existing hostname, just update the A record
3. Technitium: upsert A record (hostname → new IP)
4. If new camera: insert into Camera table with correct camera_type
5. If IP change: update Camera.ip, Camera.last_ip_change = now
6. DiscoveredCamera.state = "approved", dns_synced = True
7. load_from_db() → location_map updated
8. Return updated camera record
```

---

## Extended Camera Data

### Blackmagic Studio Camera Micro 4K G2

Polled every 10 s alongside status ping (added to `BlackmagicDriver.get_info()`):

| Field | Endpoint | Response field |
|---|---|---|
| Recording state | `GET /control/api/v1/transports/0/record` | `{"isRecording": true}` |
| Drive state | `GET /control/api/v1/media/devices` | array of connected drives |
| Remaining space | same | `{"remainingRecordTime": {"hours":1, "minutes":30}}` |
| Lens iris | `GET /control/api/v1/lens/iris` | `{"apertureStop": 2.8}` |
| Lens zoom | `GET /control/api/v1/lens/zoom` | `{"normalised": 0.5}` |
| Lens focus | `GET /control/api/v1/lens/focus` | `{"normalised": 0.7}` |
| Firmware | `GET /control/api/v1/system` | `{"deviceName": "...", "firmwareVersion": "7.9.1"}` |
| Video format | `GET /control/api/v1/video` | `{"videoFormat": {"frameRate": "25", ...}}` |

**Record control:** `PUT /control/api/v1/transports/0/record` with `{"enable": true|false}`

### Sony FR7

Polled via existing `inquiry.cgi` mechanism plus additional endpoints:

| Field | Endpoint | Response |
|---|---|---|
| Firmware | `GET /command/inquiry.cgi?inq=system` | `SoftVersion=1.00` |
| Camera name | `GET /command/inquiry.cgi?inq=network` | `CameraName=FR7-01` |
| Recording state | `GET /command/inquiry.cgi?inq=...` | *TBC — needs probing* |
| Lens/PTZ | `GET /command/ptzf.cgi` | *TBC — needs probing* |

> **Note:** Sony FR7 recording state via CGI is not confirmed from available documentation.
> If `inquiry.cgi?inq=recstate` or similar doesn't exist, recording indication may require
> the Sony Camera Remote API (separate from CGI). **Needs testing on a real FR7.**

---

## Frontend Changes

### 1. Discovery UI (`static/discovery.html` or modal in inventory)

- "Scan Now" button (calls `POST /api/discovery/scan`)
- Pending cameras table: mDNS name, IP, detected type, model, source (mDNS/DHCP/scan)
- Action buttons: **Add to inventory** (approve) / **Dismiss**
- IP-change notifications shown as orange badges on existing cameras in dashboard

### 2. Settings page (`static/settings.html`) — new Technitium section

```
┌─────────────────────────────────────────────────────┐
│ DNS Sync (Technitium)                               │
│                                                     │
│ Server URL    [http://192.168.x.x:5380         ]   │
│ API Token     [••••••••••••••••••••••••         ]   │
│ DNS Zone      [camera.ukfly02.nepgroup.io       ]   │
│ Record TTL    [300                              ]   │
│                                                     │
│ [ Test Connection ]   Status: ✓ Connected           │
└─────────────────────────────────────────────────────┘
┌─────────────────────────────────────────────────────┐
│ Camera Discovery                                    │
│                                                     │
│ Scan interval   [300] seconds                       │
│ mDNS types      [_http._tcp,_blackmagic._tcp   ]   │
│ mDNS timeout    [10] seconds                        │
│ IP scan ranges  [192.168.1.0/24,10.0.0.0/24   ]   │
│ □ Use Technitium DHCP leases for L3 discovery       │
│                                                     │
│ [ Save ]                                            │
└─────────────────────────────────────────────────────┘
```

### 3. Dashboard camera cards — extended data

For BMD cameras, the camera row expands to show:
```
┌────────────────────────────────────────────────────┐
│ ● [BMD icon]  CAM 5 · bmd-studio-01.camera...     │
│   Blackmagic Studio Camera Micro 4K G2 · v7.9.1   │
│   1080p25 · ISO 800 · f/2.8 · 🔴 REC 01:23:45     │
│   Drive: SSD-001  ████████░░ 78% (2h 14m left)    │
│   [ ■ Stop Record ]  [ Preview ]  [ Edit ]         │
└────────────────────────────────────────────────────┘
```

For Sony FR7:
```
┌────────────────────────────────────────────────────┐
│ ● [FR7 icon]  CAM 12 · fr7-stage.camera...        │
│   Sony FR7 · v1.00                                 │
│   1080p50 · Pan: 30° · Tilt: -5°                  │
│   [ Preview ]  [ Edit ]                            │
└────────────────────────────────────────────────────┘
```

### 4. WebSocket status broadcast — extended fields

Status payload extended for BMD cameras:
```json
{
  "ip": "192.168.1.50",
  "status": "online",
  "latency": 12,
  "camera_type": "blackmagic",
  "model": "Blackmagic Studio Camera Micro 4K G2",
  "is_recording": true,
  "record_duration": "01:23:45",
  "drive_remaining_hours": 2,
  "drive_remaining_minutes": 14,
  "lens_iris": 2.8,
  "lens_zoom_normalised": 0.5,
  "firmware": "7.9.1"
}
```

---

## New Python Dependencies

```
zeroconf>=0.132.0     — mDNS/Bonjour scanning
ipaddress             — stdlib, IP range iteration (already available)
```

No additional HTTP clients needed — `aiohttp` already in use for camera calls.

---

## Implementation Phases

### Phase 1 — Foundation (no UI changes)
1. `AppSetting` DB table + seed defaults
2. `app/services/technitium.py` — client with upsert/delete/health-check
3. `GET /api/settings` and `POST /api/settings` endpoints
4. Unit-testable with a real Technitium instance

### Phase 2 — Discovery engine
1. `app/services/mdns.py` — mDNS scanner
2. `app/services/probe.py` — camera type identification by IP
3. `app/services/discovery.py` — orchestrator + scheduler
4. `DiscoveredCamera` DB table
5. `app/routes/discovery.py` — scan, pending, approve, dismiss endpoints
6. Background task wired into `main.py` lifespan

### Phase 3 — Extended camera data
1. `BlackmagicDriver` — add `get_extended_info()` (recording, drive, lens)
2. `SonyDriver` — add `get_extended_info()` (recording state, lens — subject to FR7 CGI capabilities)
3. Status polling updated to fetch extended data for BMD/FR7 types
4. WebSocket payload extended with new fields

### Phase 4 — Frontend
1. Settings page — Technitium config section + discovery config section
2. Discovery review UI (`/discovery` page or modal)
3. Dashboard card extended view for BMD/FR7
4. BMD record button + drive state indicator
5. IP-change notification banner/badge

---

## Questions / Blockers Before Starting

| # | Question | Needed for | Blocks |
|---|---|---|---|
| Q1 | Does Technitium serve DHCP in your setup? | Strategy 2 (DHCP lease scan) | Phase 2 |
| Q2 | What are the exact mDNS service types for BMD and FR7? (probe required) | Strategy 1 (mDNS scan) | Phase 2 |
| Q3 | Does Sony FR7 expose recording state via `inquiry.cgi`? | FR7 extended data | Phase 3 |
| Q4 | Confirm Technitium server IP/URL | Phase 1 Technitium client | Phase 1 |

Phases 1 and 3 (extended camera data) can start immediately without Q1/Q2.
Phase 2 (discovery engine) needs Q2 confirmed before mDNS service type is wired in.
Phases can be developed and shipped independently.

---

## Files to Update When Implementing

- `requirements.txt` — add `zeroconf`
- `app/db_models.py` — add `DiscoveredCamera`, `AppSetting`, fields on `Camera`
- `app/cameras/blackmagic.py` — add `get_extended_info()`
- `app/cameras/sony.py` — add `get_extended_info()`
- `app/cameras/base.py` — add `get_extended_info()` to abstract interface
- `app/services/status.py` — call `get_extended_info()` during polling for BMD/FR7
- `main.py` — register discovery routes, start discovery background task
- `CLAUDE.md` — update architecture section
- `docs/adding-camera-types.md` — add `get_extended_info()` to interface guide
- `docs/known-issues.md` — document Sony FR7 recording state as unconfirmed
- `docs/features.md` — add discovery and extended camera data sections
