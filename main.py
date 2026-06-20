import asyncio
import os
import secrets
import sys
from contextlib import asynccontextmanager

# ── First-run bootstrap (frozen / packaged builds only) ───────────────────────
# When running as a PyInstaller binary with no .env alongside the executable,
# generate secure random credentials so the app starts cleanly out of the box.
# The generated password is printed once; the user changes it via the UI.
_dotenv_path: "str | None" = None
if getattr(sys, "frozen", False):
    _dotenv_path = os.path.join(os.path.dirname(sys.executable), ".env")
    if not os.path.exists(_dotenv_path):
        _admin_pw  = secrets.token_urlsafe(12)
        _secret_key = secrets.token_hex(32)
        with open(_dotenv_path, "w") as _f:
            _f.write(f"ADMIN_PASSWORD={_admin_pw}\n")
            _f.write(f"SECRET_KEY={_secret_key}\n")
        _border = "=" * 62
        print(f"\n{_border}")
        print("  CCD — First run: credentials generated")
        print(f"  Admin username : admin")
        print(f"  Admin password : {_admin_pw}")
        print(f"  .env written to: {_dotenv_path}")
        print("  Change the password from the Users page after logging in.")
        print(f"{_border}\n")

from dotenv import load_dotenv
load_dotenv(_dotenv_path)   # None = default search (dev/Docker)

import uvicorn
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from starlette.websockets import WebSocketDisconnect

from sqlmodel import select, func
from app.config import STATIC_DIR
from app.db import init_db, get_session
from app.db_models import Camera
from app.log import logger
from app.services.inventory import import_csv_to_db, load_from_db
from app.services.status import periodic_status_update, fast_recovery_poll, update_models
from app.services import swp08 as swp08_svc
from app.services import emberplus as emberplus_svc
from app.services import tsl as tsl_svc
from app.services import rawpanel as rawpanel_svc
from app.services.maintenance import nightly_event_prune, run_scheduler
from app.routes import auth, cameras, inventory, scenes, system, discovery, bmd, routing, monitoring
from app.routes import health as health_router
from app.routes import update as update_router
from app.routes.auth import require_auth, require_admin, require_page, seed_admin_user


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Item 3: Reject default credentials in non-dev mode
    if os.getenv("DEV_MODE", "").lower() != "true":
        if os.getenv("ADMIN_PASSWORD", "12345") == "12345" or \
           os.getenv("SECRET_KEY", "super_secret_key") == "super_secret_key":
            raise RuntimeError(
                "Default credentials detected. Set ADMIN_PASSWORD and SECRET_KEY in .env, "
                "or set DEV_MODE=true to bypass this check."
            )

    init_db()                       # create tables if missing
    seed_admin_user()               # ensure env-var admin exists in User table

    # Seed from CSV only on first run — once the DB has cameras it is the authority.
    # Use `POST /upload_csv` or the editor to modify the inventory after that.
    with get_session() as session:
        count = session.exec(select(func.count(Camera.id))).one()  # type: ignore[arg-type]
    if count == 0:
        imported = import_csv_to_db()
        logger.info(f"Fresh DB — seeded {imported} cameras from CameraSetup.csv")
    else:
        logger.info(f"DB already has {count} cameras — skipping CSV seed")

    load_from_db()
    asyncio.create_task(update_models())
    asyncio.create_task(periodic_status_update())
    asyncio.create_task(fast_recovery_poll())

    # ── Routing protocols (start only when configured) ───────────────────────
    from sqlmodel import select as sql_select
    from app.db_models import AppSetting
    from app.routes.routing import _rebuild_maps
    import json as _json

    with get_session() as _s:
        _settings = {r.key: r.value for r in _s.exec(sql_select(AppSetting)).all()}
    _rebuild_maps(_settings)

    if _settings.get("swp08_enabled", "").lower() == "true":
        _host = _settings.get("swp08_host", "")
        _port = int(_settings.get("swp08_port", "2008"))
        if _host:
            asyncio.create_task(swp08_svc.run(_host, _port))
            logger.info(f"SW-P08 task started → {_host}:{_port}")

    if _settings.get("emberplus_enabled", "").lower() == "true":
        _host = _settings.get("emberplus_host", "")
        _port = int(_settings.get("emberplus_port", "9000"))
        _path = _settings.get("emberplus_path", "")
        if _host:
            asyncio.create_task(emberplus_svc.run(_host, _port, _path))
            logger.info(f"Ember+ task started → {_host}:{_port}")

    if _settings.get("tsl_enabled", "").lower() == "true":
        _port    = int(_settings.get("tsl_port",    "8900"))
        _pgm_bit = int(_settings.get("tsl_pgm_bit", "1"))
        _pvw_bit = int(_settings.get("tsl_pvw_bit", "0"))
        asyncio.create_task(tsl_svc.run(_port, _pgm_bit, _pvw_bit))
        logger.info(f"TSL task started on UDP :{_port}")

    if _settings.get("rawpanel_enabled", "").lower() == "true":
        _port = int(_settings.get("rawpanel_port", "9923"))
        asyncio.create_task(rawpanel_svc.run(_port))
        logger.info(f"RawPanel TCP server started on :{_port}")

    # Item 6: nightly event prune
    asyncio.create_task(nightly_event_prune())
    # Item 15: scheduled actions
    asyncio.create_task(run_scheduler())

    # Self-update: background GitHub release check (runs every 24 h)
    from app.services import updater as _updater_svc
    asyncio.create_task(_updater_svc.start_background_checker())

    yield


app = FastAPI(title="Camera Control Dashboard", version="1.0", lifespan=lifespan)

app.add_middleware(SessionMiddleware, secret_key=os.getenv("SECRET_KEY", "super_secret_key"))

# Item 4 (v1.3.0): Restrict CORS to known origins instead of wildcard.
# Set ALLOWED_ORIGINS in .env as a comma-separated list, e.g.:
#   ALLOWED_ORIGINS=http://localhost:5000,http://ccd.local:5000
_allowed_origins = [
    o.strip()
    for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:5000").split(",")
    if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# ── Auth: public routes (no require_auth) ────────────────────────────────────
app.include_router(auth.router)          # /login, /logout — must stay public

# ── Auth: protected API routers ───────────────────────────────────────────────
_auth = [Depends(require_auth)]

app.include_router(cameras.router,    dependencies=_auth)
app.include_router(inventory.router,  dependencies=_auth)   # per-route require_page("edit_csv") on writes
app.include_router(scenes.router,     dependencies=[Depends(require_page("scene_settings"))])
app.include_router(system.router,     dependencies=_auth)   # per-route require_page / require_admin on pages
app.include_router(discovery.router,  dependencies=[Depends(require_page("discovery"))])
app.include_router(bmd.router,        dependencies=[Depends(require_page("bmd"))])
app.include_router(routing.router,    dependencies=[Depends(require_page("routing"))])
app.include_router(monitoring.router, dependencies=[Depends(require_page("monitoring"))])
# /health and /metrics must stay public (Docker healthcheck + Prometheus scraper).
# auth on /api/system/backup is applied directly in health.py.
app.include_router(health_router.router)
# /api/health is public; /api/version and /api/update/* carry per-route auth.
app.include_router(update_router.router)


# ── 401 handler: redirect browsers to /login, return JSON for API clients ────

@app.exception_handler(401)
async def _auth_redirect(request: Request, exc):
    accept = request.headers.get("accept", "")
    if "text/html" in accept:
        next_url = request.url.path
        return RedirectResponse(f"/login?next={next_url}", status_code=302)
    return JSONResponse({"detail": getattr(exc, "detail", "Not authenticated")}, status_code=401)


@app.exception_handler(403)
async def _forbidden(request: Request, exc):
    accept = request.headers.get("accept", "")
    if "text/html" in accept:
        return RedirectResponse("/", status_code=302)
    return JSONResponse({"detail": getattr(exc, "detail", "Forbidden")}, status_code=403)


@app.exception_handler(WebSocketDisconnect)
async def _ws_disconnect(_request: Request, _exc: WebSocketDisconnect):
    return


if __name__ == "__main__":
    import sys
    import socket

    bind_host = os.getenv("BIND_HOST", "0.0.0.0")
    bind_port = int(os.getenv("BIND_PORT", "5000"))

    # Collect non-loopback IPv4 addresses to show in the startup banner
    def _lan_urls(port: int) -> list[str]:
        urls = []
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if not ip.startswith("127."):
                    urls.append(f"http://{ip}:{port}")
        except Exception:
            pass
        return urls or [f"http://<host-ip>:{port}"]

    logger.info("╔════════════════════════════════════════════════════════════╗")
    logger.info("║  Camera Control Dashboard — Starting                       ║")
    logger.info("╚════════════════════════════════════════════════════════════╝")
    logger.info(f"Python {sys.version.split()[0]} | binding on {bind_host}:{bind_port}")
    for url in _lan_urls(bind_port):
        logger.info(f"  LAN access: {url}")
    logger.info("Press Ctrl+C to stop")

    try:
        uvicorn.run("main:app", host=bind_host, port=bind_port, reload=False, log_level="info")
    except KeyboardInterrupt:
        logger.info("\n╔════════════════════════════════════════════════════════════╗")
        logger.info("║  Shutdown initiated                                        ║")
        logger.info("╚════════════════════════════════════════════════════════════╝")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        sys.exit(1)
