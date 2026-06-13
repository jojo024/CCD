import asyncio
import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from starlette.websockets import WebSocketDisconnect

from sqlmodel import select, func
from app.config import STATIC_DIR
from app.db import init_db, get_session
from app.db_models import Camera
from app.log import logger
from app.services.inventory import import_csv_to_db, load_from_db
from app.services.status import periodic_status_update, fast_recovery_poll
from app.services import swp08 as swp08_svc
from app.services import emberplus as emberplus_svc
from app.services import tsl as tsl_svc
from app.services import rawpanel as rawpanel_svc
from app.services.maintenance import nightly_event_prune, run_scheduler
from app.routes import auth, cameras, inventory, scenes, system, discovery, bmd, routing, monitoring
from app.routes import health as health_router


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

    yield


app = FastAPI(title="Camera Control Dashboard", version="1.0", lifespan=lifespan)

app.add_middleware(SessionMiddleware, secret_key=os.getenv("SECRET_KEY", "super_secret_key"))
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

app.include_router(auth.router)
app.include_router(cameras.router)
app.include_router(inventory.router)
app.include_router(scenes.router)
app.include_router(system.router)
app.include_router(discovery.router)
app.include_router(bmd.router)
app.include_router(routing.router)
app.include_router(monitoring.router)
app.include_router(health_router.router)


@app.exception_handler(WebSocketDisconnect)
async def _ws_disconnect(_request: Request, _exc: WebSocketDisconnect):
    return


if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=5000, reload=False)
