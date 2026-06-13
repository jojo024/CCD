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
from app.services.status import periodic_status_update
from app.routes import auth, cameras, inventory, scenes, system
from app.routes import discovery as discovery_router
from app.routes import bmd as bmd_router


@asynccontextmanager
async def lifespan(app: FastAPI):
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
app.include_router(discovery_router.router)
app.include_router(bmd_router.router)


@app.exception_handler(WebSocketDisconnect)
async def _ws_disconnect(_request: Request, _exc: WebSocketDisconnect):
    return


if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=5000, reload=False)
