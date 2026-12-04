# Camera Control Dashboard (CCD)

Real-time monitoring and control for Panasonic, Sony and BMD cameras across distributed locations. Browser-based dashboard with WebSocket live updates, multiple protocol support and routing/tally integration.

**Current Version:** v1.3.0

## Quick Start

### Requirements
- **Python 3.10+** or **Docker**
- Network access to cameras on your LAN
- Modern web browser (Chrome, Firefox, Safari, Edge)

### Local Installation (Linux / macOS / Windows)

```bash
# Clone the repository
git clone <repo-url>
cd CCD

# Create Python virtual environment
python -m venv venv

# Activate virtual environment
# Linux / macOS:
source venv/bin/activate
# Windows:
venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Create .env file (copy template and customize)
cp .env.example .env

# Edit .env with your credentials and settings
# CRITICAL: Change SECRET_KEY, ADMIN_PASSWORD, and ALLOWED_ORIGINS
# See INSTALL.md for detailed .env documentation

# Initialize database and run
python main.py
```

Access the dashboard at `http://localhost:5000` → login with credentials from `.env`.

### Docker Installation (Recommended for Production)

```bash
# Clone the repository
git clone <repo-url>
cd CCD

# Create .env file
cp .env.example .env

# Edit .env (see INSTALL.md for settings)

# Start the service
docker-compose up -d

# View logs
docker-compose logs -f ccd

# Stop the service
docker-compose down
```

Access the dashboard at `http://localhost:5000` on the machine running Docker.

## Installation Guides

- **Windows**: See [INSTALL.md](INSTALL.md) → Windows section
- **Linux/Ubuntu**: See [INSTALL.md](INSTALL.md) → Linux section
- **Docker**: See [INSTALL.md](INSTALL.md) → Docker section
- **Troubleshooting**: See [INSTALL.md](INSTALL.md) → Troubleshooting

## Features

### Dashboard
- Real-time camera status grid with latency visualization
- Fleet-wide statistics and health overview
- 5-tier latency color system (20/50/100/200 ms thresholds)
- Full-text search and filtering by status

### Camera Control
- PTZ control (Panasonic, Sony, Blackmagic)
- Scene management (define, apply, copy, upload)
- Video format and frequency switching
- Time synchronization across all cameras
- Bulk operations (command selection per camera or location)

### Advanced Features
- **Routing Protocols**: SW-P08, Ember+, TSL UMD tally
- **Real-time Tally**: PGM/PVW overlay on dashboard
- **Event History**: Camera online/offline and tally transitions
- **Monitoring Page**: Uptime stats, most-used cameras, event timeline
- **Snapshots Grid**: Auto-rotating snapshot preview
- **Prometheus Metrics**: Integration with monitoring stacks
- **Scheduled Actions**: Automatic PTZ home, time sync at configured times
- **Discovery**: mDNS, DHCP lease, and CIDR range scanning

### Protocols Supported
- **Cameras**: Panasonic (UE150/UE70/HE130/HR140), Sony FR7, Blackmagic Studio Camera Micro
- **Routing**: SW-P08 (Grass Valley), Ember+ (Lawo), TSL UMD (Grass Valley), RawPanel (SKAARHOJ)
- **Features**: HTTP REST, CGI, TCP, UDP, WebSocket, MJPEG streaming

## Architecture

**Full documentation:** See [docs/architecture.md](docs/architecture.md)

### Tech Stack
- **Backend**: Python 3.10+, FastAPI, Uvicorn
- **Database**: SQLite (WAL mode for concurrent access)
- **Frontend**: Vanilla JavaScript, HTML5, CSS3
- **Real-time**: WebSocket for dashboard updates
- **Async**: Full asyncio event loop (non-blocking I/O)

### Directory Structure
```
CCD/
├── main.py                 Entry point (uvicorn runner)
├── requirements.txt        Python dependencies
├── docker-compose.yml      Docker deployment config
├── .env.example            Environment variable template
├── CameraSetup.example.csv Camera inventory import format (copy to CameraSetup.csv)
├── ccd.db                  SQLite database (gitignored, created at runtime)
├── app/
│   ├── config.py           Paths, constants, format/frequency maps
│   ├── state.py            Shared runtime state + locks
│   ├── db.py               SQLite engine + session helper
│   ├── db_models.py        SQLModel Camera / AppSetting tables
│   ├── cameras/            Camera driver implementations (Panasonic, Sony, BMD)
│   ├── services/           Business logic (status polling, inventory, discovery, routing, tally)
│   └── routes/             API endpoints (cameras, scenes, routing, monitoring, etc.)
├── static/                 Frontend assets (HTML, JS, CSS)
├── bridge/                 Node.js Ember+ bridge (if using Ember+ routing)
├── logs/                   Application logs (gitignored)
├── snapshots/              Camera snapshots (gitignored)
└── docs/                   Architecture, roadmap, known issues
```

## Configuration

### .env File (Required)

Copy `.env.example` to `.env` and customize:

```bash
# Security — MUST change before deploying
SECRET_KEY=<generate-random-string>
ADMIN_PASSWORD=<secure-password>
DEV_MODE=false

# Network — where browsers access the app
ALLOWED_ORIGINS=http://localhost:5000

# LRC routing (optional)
LRC_HOST=<your-lrc-ip>
LRC_PORT=40001

# Blackmagic auth (optional)
BMD_API_TOKEN=<bearer-token>
```

See [INSTALL.md](INSTALL.md) for full `.env` documentation and advanced settings.

### Camera Inventory

1. **Initial Setup**: Copy `CameraSetup.example.csv` to `CameraSetup.csv` (project root, or next to the binary); it is imported on first run. It is git-ignored, so a real inventory is never committed
   - Required columns: `CAM NUMBER`, `IP`, `Cam Type`, `LOCATION`
   - See CSV schema in [docs/architecture.md](docs/architecture.md)

2. **After First Run**: Use web UI at `/` → Inventory editor, or:
   - `POST /api/cameras/upload_csv` to re-import CSV
   - `GET /get_csv` to export current inventory

3. **Discovery**: Auto-find cameras at `/discovery` → scan mDNS/DHCP/CIDR ranges

## Running

### Local Development
```bash
source venv/bin/activate  # or: venv\Scripts\activate on Windows
python main.py
```
- Logs stream to console
- `Ctrl+C` to stop
- Auto-reload disabled (set `reload=True` in main.py if needed during development)

### Production (Linux/Ubuntu)

**Option A: systemd service** (see [INSTALL.md](INSTALL.md) → Systemd)
```bash
sudo systemctl start ccd
sudo systemctl enable ccd     # auto-start on boot
sudo systemctl status ccd
```

**Option B: Docker** (see Docker section above)

**Option C: Supervisor or other process manager** — see [INSTALL.md](INSTALL.md) → Process Managers

### Production (Windows)

**Option A: NSSM (Non-Sucking Service Manager)** (see [INSTALL.md](INSTALL.md) → Windows)
```bash
nssm install CCD "C:\path\to\python.exe" "C:\path\to\main.py"
nssm start CCD
```

**Option B: Docker Desktop** (see Docker section above)

## Monitoring & Troubleshooting

### Health Check
```bash
curl http://localhost:5000/health
# Returns: {"status":"ok","cameras_total":150,"cameras_online":145}
```

### Metrics
```bash
curl http://localhost:5000/metrics
# Prometheus text format: camera gauges, latencies, online counts
```

### Logs
- **Local**: Stdout when running `python main.py`
- **Docker**: `docker-compose logs -f ccd`
- **Systemd**: `journalctl -u ccd -f`
- **Application logs**: Saved to `logs/` directory

### Common Issues

| Issue | Solution |
|-------|----------|
| "Default credentials detected" on startup | Set `SECRET_KEY` and `ADMIN_PASSWORD` in `.env`, or set `DEV_MODE=true` for development |
| `no such column` database error | Run with fresh DB or run migration: `python -c "from app.db import init_db; init_db()"` |
| Cameras show "Offline" | Check network connectivity, firewall rules, camera IP addresses in inventory |
| Login page redirects infinitely | Ensure `ALLOWED_ORIGINS` includes your browser's origin |
| 502/503 errors in Docker | Check `docker-compose logs ccd`, verify camera LAN access with `docker exec ccd ping <camera-ip>` |

See [INSTALL.md](INSTALL.md) → Troubleshooting for more.

## Development

### Code Structure
- **Drivers**: Add new camera types in `app/cameras/` — see [docs/adding-camera-types.md](docs/adding-camera-types.md)
- **Routes**: API endpoints in `app/routes/`
- **Services**: Background tasks (polling, discovery, tally) in `app/services/`
- **Frontend**: Vanilla JS (no build step) in `static/`

### Running Tests
No automated test suite. Validation is manual against live/simulated cameras. CI runs syntax + import checks on every commit (see `.github/workflows/ci.yml`).

### Building a Release
```bash
git tag v1.x.x
git push origin v1.x.x
```
GitHub Actions automatically creates a Release with generated notes.

## Documentation

- **[Architecture](docs/architecture.md)** — System design, module layout, real-time updates, routing protocols
- **[Roadmap](docs/roadmap.md)** — Upcoming features, planned improvements
- **[Known Issues](docs/known-issues.md)** — Active bugs, design decisions, resolved issues
- **[Adding Camera Types](docs/adding-camera-types.md)** — Step-by-step driver implementation guide
- **[Installation (Detailed)](INSTALL.md)** — Platform-specific setup, systemd, Docker networking, troubleshooting

## Support

- Report issues: [GitHub Issues](https://github.com/your-org/CCD/issues)
- Questions: See documentation above and [docs/known-issues.md](docs/known-issues.md) Design Decisions section

## License

[Your License Here]

## Changelog

See [CHANGELOG.md](CHANGELOG.md) for full version history and release notes.

---

**Version**: v1.3.0 (in progress)  
**Last Updated**: 2026-06-14  
**Maintainer**: Jozef Sopoliga
