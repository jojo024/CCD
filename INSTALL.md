# Installation & Deployment Guide

Comprehensive instructions for installing Camera Control Dashboard on any machine.

## Table of Contents

1. [Linux/Ubuntu (Recommended for Servers)](#linuxubuntu)
2. [macOS](#macos)
3. [Windows](#windows)
4. [Docker (Recommended for Production)](#docker)
5. [Configuration (.env)](#configuration)
6. [Verification & Health Checks](#verification)
7. [Troubleshooting](#troubleshooting)

---

## Linux/Ubuntu

### Prerequisites
- Ubuntu 20.04 LTS or newer (or any modern Linux distro)
- Python 3.10 or newer: `sudo apt update && sudo apt install python3.10 python3.10-venv python3-pip`
- Git: `sudo apt install git`
- Curl (for health checks): `sudo apt install curl`

### Installation Steps

```bash
# Clone repository
git clone <repo-url> /opt/ccd
cd /opt/ccd

# Create Python virtual environment
python3.10 -m venv venv

# Activate virtual environment
source venv/bin/activate

# Upgrade pip
pip install --upgrade pip

# Install Python dependencies
pip install -r requirements.txt

# Create .env file
cp .env.example .env

# Edit .env with your settings
nano .env
# Required changes:
#   - Change SECRET_KEY to a random string (e.g., `openssl rand -hex 32`)
#   - Change ADMIN_PASSWORD to your desired password
#   - Set DEV_MODE=false
#   - Set ALLOWED_ORIGINS to your server hostname/IP
```

### Method 1: Run as Background Service (Recommended)

#### Option A: Systemd Service File

Create `/etc/systemd/system/ccd.service`:

```ini
[Unit]
Description=Camera Control Dashboard
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=www-data
WorkingDirectory=/opt/ccd
Environment="PATH=/opt/ccd/venv/bin"
Environment="PYTHONUNBUFFERED=1"
ExecStart=/opt/ccd/venv/bin/python main.py
Restart=always
RestartSec=10

# Security
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=/opt/ccd/ccd.db /opt/ccd/logs /opt/ccd/snapshots /opt/ccd/scenefiles

[Install]
WantedBy=multi-user.target
```

Enable and start the service:

```bash
# Reload systemd daemon
sudo systemctl daemon-reload

# Enable auto-start on boot
sudo systemctl enable ccd

# Start the service
sudo systemctl start ccd

# Check status
sudo systemctl status ccd

# View logs (live)
sudo journalctl -u ccd -f

# Stop the service
sudo systemctl stop ccd
```

#### Option B: Supervisor

If your system doesn't use systemd, use Supervisor:

```bash
sudo apt install supervisor
```

Create `/etc/supervisor/conf.d/ccd.conf`:

```ini
[program:ccd]
directory=/opt/ccd
command=/opt/ccd/venv/bin/python main.py
autostart=true
autorestart=true
startsecs=10
stopwaitsecs=10
stderr_logfile=/var/log/ccd/stderr.log
stdout_logfile=/var/log/ccd/stdout.log
environment=PATH="/opt/ccd/venv/bin",PYTHONUNBUFFERED="1"
user=www-data
```

```bash
# Create log directory
sudo mkdir -p /var/log/ccd
sudo chown www-data:www-data /var/log/ccd

# Reload supervisor
sudo supervisorctl reread
sudo supervisorctl update

# Start service
sudo supervisorctl start ccd

# View logs
tail -f /var/log/ccd/stdout.log
```

### Method 2: Run in Terminal (Development)

```bash
cd /opt/ccd
source venv/bin/activate
python main.py
```

### Networking Setup

#### Access from Other Machines

By default, the app only listens on `127.0.0.1` (localhost). To access from other machines:

1. **Option A: Use a reverse proxy** (recommended)

   Install nginx:
   ```bash
   sudo apt install nginx
   ```

   Create `/etc/nginx/sites-available/ccd`:
   ```nginx
   server {
       listen 80;
       server_name ccd.yourdomain.com;
       
       location / {
           proxy_pass http://127.0.0.1:5000;
           proxy_set_header Host $host;
           proxy_set_header X-Real-IP $remote_addr;
           proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
           proxy_set_header X-Forwarded-Proto $scheme;
           
           # WebSocket support
           proxy_http_version 1.1;
           proxy_set_header Upgrade $http_upgrade;
           proxy_set_header Connection "upgrade";
       }
   }
   ```

   ```bash
   sudo ln -s /etc/nginx/sites-available/ccd /etc/nginx/sites-enabled/
   sudo nginx -t
   sudo systemctl restart nginx
   ```

   Update `.env`:
   ```
   ALLOWED_ORIGINS=http://ccd.yourdomain.com
   ```

2. **Option B: Modify main.py** (not recommended for production)

   Edit `main.py` line 163:
   ```python
   # Change from:
   uvicorn.run("main:app", host="127.0.0.1", port=5000, reload=False)
   # To:
   uvicorn.run("main:app", host="0.0.0.0", port=5000, reload=False)
   ```

   Then restart the service. **Warning**: This exposes the app directly to the network without authentication proxies.

### Updating

```bash
cd /opt/ccd
git pull origin master
source venv/bin/activate
pip install -r requirements.txt
sudo systemctl restart ccd
```

---

## macOS

### Prerequisites
- Python 3.10+: Install via [Homebrew](https://brew.sh)
  ```bash
  brew install python@3.10
  ```
- Git (included with Xcode Command Line Tools)

### Installation

```bash
# Clone repository
git clone <repo-url> ~/ccd
cd ~/ccd

# Create virtual environment
python3.10 -m venv venv

# Activate
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Create .env
cp .env.example .env
nano .env  # Edit with your credentials
```

### Run as Background Service (LaunchAgent)

Create `~/Library/LaunchAgents/com.ccd.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.ccd.dashboard</string>
    <key>ProgramArguments</key>
    <array>
        <string>/Users/YOUR_USERNAME/ccd/venv/bin/python</string>
        <string>/Users/YOUR_USERNAME/ccd/main.py</string>
    </array>
    <key>WorkingDirectory</key>
    <string>/Users/YOUR_USERNAME/ccd</string>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/Users/YOUR_USERNAME/ccd/logs/stdout.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/YOUR_USERNAME/ccd/logs/stderr.log</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PYTHONUNBUFFERED</key>
        <string>1</string>
    </dict>
</dict>
</plist>
```

Replace `YOUR_USERNAME` with your macOS username.

```bash
# Load the service
launchctl load ~/Library/LaunchAgents/com.ccd.plist

# Check status
launchctl list | grep ccd

# View logs
tail -f ~/ccd/logs/stdout.log
```

### Run Manually
```bash
cd ~/ccd
source venv/bin/activate
python main.py
```

---

## Windows

### Prerequisites
- Python 3.10+: Download from [python.org](https://www.python.org/downloads/)
  - **Important**: Check "Add Python to PATH" during installation
- Git: Download from [git-scm.com](https://git-scm.com)
- PowerShell (built-in)

### Installation

```powershell
# Clone repository (run from desired location)
git clone <repo-url> C:\CCD
cd C:\CCD

# Create virtual environment
python -m venv venv

# Activate virtual environment
venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Create .env file
copy .env.example .env

# Edit .env (use Notepad or your editor)
notepad .env
```

### Method 1: Run as Windows Service (NSSM)

NSSM (Non-Sucking Service Manager) wraps any console app as a Windows service.

```powershell
# Download NSSM (run as Administrator)
# From: https://nssm.cc/download
# Extract nssm.exe to: C:\nssm\

cd C:\nssm

# Install CCD service
nssm install CCD `
  C:\CCD\venv\Scripts\python.exe `
  C:\CCD\main.py

# Configure service
nssm set CCD AppDirectory C:\CCD
nssm set CCD AppExit Default Restart
nssm set CCD AppRestartDelay 10000

# Start the service
nssm start CCD

# Check status
nssm status CCD

# View logs
C:\nssm\nssm dump CCD
```

To stop/remove:
```powershell
nssm stop CCD
nssm remove CCD confirm
```

### Method 2: Run as Windows Task Scheduler

Create a scheduled task:

1. Open **Task Scheduler** (search "Task Scheduler" in Start menu)
2. Click **Create Task...**
3. **General** tab:
   - Name: `CCD Dashboard`
   - Check: "Run whether user is logged in or not"
   - Check: "Run with highest privileges"
4. **Triggers** tab:
   - Click **New...**
   - Select: "At startup"
   - Click **OK**
5. **Actions** tab:
   - Click **New...**
   - Action: "Start a program"
   - Program: `C:\CCD\venv\Scripts\python.exe`
   - Arguments: `C:\CCD\main.py`
   - Start in: `C:\CCD`
   - Click **OK**
6. **Conditions** tab:
   - Uncheck "Stop if on battery power"
7. **Settings** tab:
   - Check: "Allow task to be run on demand"
   - Check: "If the running task does not end when requested, force it to stop"
   - Set restart interval as desired
8. Click **OK**

### Method 3: Run Manually (Development)

```powershell
cd C:\CCD
venv\Scripts\activate
python main.py
```

### Networking Setup

Similar to Linux (see Linux section). Or modify `main.py` line 163 to listen on `0.0.0.0:5000`.

Update `.env`:
```
ALLOWED_ORIGINS=http://your-machine-ip:5000
```

---

## Docker

Docker is the recommended approach for production deployments.

### Prerequisites
- Docker Desktop (macOS/Windows) or Docker Engine + Docker Compose (Linux)
  - Download: https://www.docker.com/products/docker-desktop
  - Linux: `sudo apt install docker.io docker-compose`

### Installation

```bash
# Clone repository
git clone <repo-url>
cd CCD

# Copy and edit .env
cp .env.example .env
nano .env  # Edit SECRET_KEY, ADMIN_PASSWORD, ALLOWED_ORIGINS

# Start the service
docker-compose up -d

# Verify it's running
docker-compose ps
curl http://localhost:5000/health
```

### Networking in Docker

The Docker container needs access to cameras on your LAN:

1. **Option A: Host Network** (Linux only, currently configured in `docker-compose.yml`)
   - Container shares the host's network stack
   - Can access cameras at same IPs as the host machine
   - **Not available on Docker Desktop**

2. **Option B: Docker Desktop + Network Bridge**
   - On macOS/Windows, Docker runs in a VM
   - Cameras must be accessible from the Docker VM
   - Modify `docker-compose.yml`:
     ```yaml
     services:
       ccd:
         # Remove: network_mode: host
         ports:
           - "5000:5000"
     ```
   - Ensure Docker VM can reach your camera LAN (may need VPN or routing config)

3. **Option C: Expose Docker to LAN (macOS/Windows)**
   - Use Docker Desktop's bridge settings or port forwarding
   - Access the app from another machine via: `http://docker-host-ip:5000`
   - Update `ALLOWED_ORIGINS` in `.env` accordingly

### Management

```bash
# View logs (live)
docker-compose logs -f ccd

# Stop the service
docker-compose down

# Rebuild image after code changes
docker-compose build
docker-compose up -d

# Inspect running container
docker exec ccd bash

# Run a command in the container
docker exec ccd python -c "from app.db import init_db; init_db()"

# Restart the service
docker-compose restart ccd
```

### Volume Persistence

Data persists in Docker volumes (defined in `docker-compose.yml`):
- `ccd.db` — SQLite database
- `logs/` — Application logs
- `snapshots/` — Camera snapshots
- `scenefiles/` — Scene definition files

These survive container rebuild/restart.

### Docker on Linux with Network Access

For a Linux server with direct camera access:

```bash
# Ensure user is in docker group
sudo usermod -aG docker $USER
newgrp docker

# docker-compose.yml should have: network_mode: host

# Start
docker-compose up -d

# The container uses the host network, so cameras are accessible
curl http://localhost:5000/health
```

---

## Configuration

### .env File

All configuration is in `.env` (created from `.env.example`).

#### Required Settings

```bash
# Application security — MUST be changed before production deployment
SECRET_KEY=<generate-random-string>
# Generate with: openssl rand -hex 32  (on Linux/macOS)
#             or use: https://www.uuidgenerator.net/

ADMIN_USERNAME=admin
ADMIN_PASSWORD=<secure-password>

# Network access — where browsers will connect from
ALLOWED_ORIGINS=http://localhost:5000
# For production: ALLOWED_ORIGINS=http://ccd.yourdomain.com,http://192.168.1.10:5000

# Development only
DEV_MODE=false
# Set to true during local development to bypass credential checks
```

#### Optional Settings

```bash
# LRC routing integration
LRC_HOST=192.168.102.250
LRC_PORT=40001

# Blackmagic camera Bearer token
BMD_API_TOKEN=<your-token>

# Event retention (days)
EVENT_RETENTION_DAYS=30

# Routing protocols (configured via /api/routing/settings in UI)
# SW_P08_ENABLED=false
# SW_P08_HOST=
# EMBERPLUS_ENABLED=false
# EMBERPLUS_HOST=
# TSL_ENABLED=false
# TSL_PORT=8900
```

### Camera Inventory (CameraSetup.csv)

For first-time setup, copy `CameraSetup.example.csv` to `CameraSetup.csv` and fill in your cameras. Put it in the project root (running from source) or next to the executable (release binary). It is only read when the database is empty, and it is git-ignored so a real inventory is never committed. You can also start empty and add cameras in the editor (`/edit`), by CSV upload, or via Discovery.

```csv
CAM NUMBER,IP,Cam Type,LOCATION,Colour,Status,Name,Username,Password
1,192.168.1.100,150,Studio A,BLACK,,,,
3,192.168.1.110,FR7,Gallery,,,,,
4,192.168.1.120,MICRO,Control Room,,,,,
```

Columns:
- `NUM`: Camera number (unique identifier)
- `IP`: IP address on LAN
- `TYPE`: `panasonic` | `sony` | `blackmagic`
- `LOCATION`: Human-readable location (for grouping in UI)
- `NAME` (optional): Friendly camera name
- `FREQUENCY` (optional): Default video frequency for this camera
- `FORMAT` (optional): Default video format for this camera

### Advanced Configuration

All AppSettings are stored in the `AppSetting` SQLite table. After first startup, edit them via:
- Web UI: `/` → Inventory editor (some settings)
- API: `GET/PUT /api/routing/settings`, `/api/system/settings`
- Database directly: `sqlite3 ccd.db "SELECT * FROM appsetting;"`

---

## Verification & Health Checks

### Application Health

```bash
curl http://localhost:5000/health
# Expected response:
# {"status":"ok","cameras_total":150,"cameras_online":145}
```

### Prometheus Metrics

```bash
curl http://localhost:5000/metrics
# Returns text-format Prometheus metrics for monitoring
```

### Dashboard Access

1. Open browser: `http://localhost:5000` (or your configured hostname)
2. Login with `ADMIN_USERNAME` and `ADMIN_PASSWORD` from `.env`
3. Verify camera grid displays and updates in real-time

### Database Verification

```bash
# Check database size and camera count
sqlite3 ccd.db "SELECT COUNT(*) as camera_count FROM camera;"
sqlite3 ccd.db "SELECT COUNT(*) as event_count FROM cameraevent;"
```

### Log Output

**Local development:**
```bash
tail -f logs/app.log
```

**Systemd:**
```bash
sudo journalctl -u ccd -f
```

**Docker:**
```bash
docker-compose logs -f ccd
```

---

## Troubleshooting

### Application Won't Start

**Error: "Default credentials detected"**
```
RuntimeError: Default credentials detected. Set ADMIN_PASSWORD and SECRET_KEY in .env
```
**Solution**: Edit `.env` and set `SECRET_KEY` and `ADMIN_PASSWORD` to non-default values. Or set `DEV_MODE=true` for development.

**Error: "address already in use"**
```
OSError: [Errno 48] Address already in use
```
**Solution**: Port 5000 is already in use. Either:
- Stop other applications on port 5000
- Change port in `main.py` line 163: `port=5001`

**Error: "no such column: camera.maintenance"**
```
sqlite3.OperationalError: no such column: camera.maintenance
```
**Solution**: Database schema from old version. Delete `ccd.db` and restart (will re-seed from CSV), or run migration:
```bash
python -c "from app.db import init_db; init_db()"
```

### Cameras Show "Offline"

1. **Check network connectivity**:
   ```bash
   ping <camera-ip>
   curl http://<camera-ip>/cgi-bin/aw_cam?cmd=getstatus  # for Panasonic
   ```

2. **Check firewall rules** on the machine running CCD:
   ```bash
   # Linux: check outbound rules
   sudo iptables -L -n
   # Or check if HTTP is blocked
   ```

3. **Verify camera IPs** in inventory match actual LAN IPs

4. **Check camera credentials** (if auth required)

### Logs Show Connection Errors

**"Connection timed out"** or **"No route to host"**
- Camera is unreachable on the network
- Check firewall, DNS resolution, network routing
- Verify camera IP and port in inventory

**"401 Unauthorized"** (for Panasonic cameras)
- Some Panasonic models require authentication
- Check camera web UI for credentials
- Update in inventory or add to `.env`

### WebSocket Disconnects / Dashboard Not Updating

1. **Check browser console** (F12 → Console tab) for errors
2. **Verify ALLOWED_ORIGINS** includes your browser's origin:
   ```bash
   # If accessing from: http://example.com:8080
   # .env should have: ALLOWED_ORIGINS=http://example.com:8080
   ```
3. **Check firewall** allows WebSocket connections (port 5000)
4. **Restart the application**

### Database Locked / Performance Issues

**"database is locked"** error:
- SQLite WAL mode is enabled (correct configuration)
- Multiple processes writing simultaneously
- **Solution**: Ensure only one CCD instance is running
  ```bash
  ps aux | grep main.py  # Check for multiple processes
  ```

**Slow queries or high CPU:**
- Too many cameras (150+ may need performance tuning)
- Check status polling interval in `app/services/status.py`
- Reduce polling frequency or number of cameras per batch

### Docker Issues

**"network_mode: host not supported on this platform"**
- You're running Docker Desktop (macOS/Windows), not native Linux
- Remove `network_mode: host` from `docker-compose.yml`
- Configure port forwarding or bridge networking instead

**Container exits immediately:**
```bash
docker-compose logs ccd  # View error output
# Common causes: credential error, missing .env, database issue
```

**Can't reach cameras from Docker:**
- Docker container and cameras must be on same network
- On Docker Desktop: cameras must be accessible from the VM
- Solution: Use `host` network mode on Linux, or configure routing on macOS/Windows

### Firewall & Network Issues

**Can't access dashboard from another machine:**

1. Check firewall allows port 5000:
   ```bash
   # Linux: sudo ufw allow 5000/tcp
   # Windows: Settings → Windows Defender Firewall → Allow app through firewall → Python
   ```

2. Verify ALLOWED_ORIGINS in `.env`:
   ```bash
   ALLOWED_ORIGINS=http://<your-machine-ip>:5000
   ```

3. Access from other machine:
   ```bash
   http://<your-machine-ip>:5000
   ```

### Performance Tuning

For deployments with 150+ cameras:

1. **Increase status polling interval** in `app/services/status.py`
2. **Batch camera operations** via `asyncio.gather()` (already done)
3. **Use connection pooling** (v1.3.0 Item 2 — in progress)
4. **Scale database** with WAL mode (enabled by default)
5. **Monitor with Prometheus** (`/metrics` endpoint)

---

## Support

- **Documentation**: See `README.md` and `docs/` directory
- **Issues**: Report at GitHub Issues
- **Logs**: Check `logs/` directory or systemd journal

---

**Last Updated**: 2026-06-14
