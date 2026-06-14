# Quick Start Guide

Get Camera Control Dashboard running in 5 minutes.

## Option 1: Docker (Recommended — 2 minutes)

```bash
# Clone repository
git clone <repo-url>
cd CCD

# Create .env
cp .env.example .env
nano .env  # Edit: SECRET_KEY, ADMIN_PASSWORD, ALLOWED_ORIGINS

# Run
docker-compose up -d

# Access
open http://localhost:5000
```

Done. Access at `http://localhost:5000`.

**Verify:** `curl http://localhost:5000/health`

---

## Option 2: Local Python (5 minutes)

### Linux/macOS

```bash
git clone <repo-url>
cd CCD

# Run setup wizard
python3 setup-wizard.py init

# Start
./scripts/start-ccd-linux.sh
```

### Windows

```powershell
git clone <repo-url>
cd CCD

# Run setup wizard
python setup-wizard.py init

# Start
.\scripts\start-ccd-windows.ps1
```

Access at `http://localhost:5000`.

---

## Configuration

Edit `.env` before first run:

| Setting | Required | Example |
|---------|----------|---------|
| `SECRET_KEY` | ✓ | Random string (auto-generated) |
| `ADMIN_PASSWORD` | ✓ | Your password |
| `ALLOWED_ORIGINS` | ✓ | `http://localhost:5000` |
| `LRC_HOST` | Optional | `192.168.1.100` |
| `BMD_API_TOKEN` | Optional | Your token |

---

## Troubleshooting

**"Default credentials detected"**
→ Edit `.env` and set `SECRET_KEY` and `ADMIN_PASSWORD`

**"Connection refused"**
→ App not running. Check: `docker-compose logs` or console output

**"Cameras offline"**
→ Check network connectivity to cameras. Verify IP addresses in inventory.

---

## Next Steps

1. **Login**: Use `ADMIN_USERNAME` (default: `admin`) and `ADMIN_PASSWORD` from `.env`
2. **Add cameras**: Upload `CameraSetup.csv` or use Discovery at `/discovery`
3. **Configure routing** (optional): Go to `/routing` page for SW-P08, Ember+, TSL
4. **Set up alerts** (optional): Configure webhook URLs in Inventory settings

---

## Full Documentation

- Installation details: [INSTALL.md](INSTALL.md)
- Architecture: [docs/architecture.md](docs/architecture.md)
- Roadmap: [docs/roadmap.md](docs/roadmap.md)
- Known issues: [docs/known-issues.md](docs/known-issues.md)

**Version**: v1.3.0 | **Updated**: 2026-06-14
