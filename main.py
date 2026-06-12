import asyncio
import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from starlette.websockets import WebSocketDisconnect

from app.config import STATIC_DIR
from app.db import init_db
from app.services.inventory import import_csv_to_db, load_from_db
from app.services.status import periodic_status_update
from app.routes import auth, cameras, inventory, scenes, system


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()                   # create tables if missing
    import_csv_to_db()          # seed/update DB from CSV
    load_from_db()              # populate runtime location_map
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


@app.exception_handler(WebSocketDisconnect)
async def _ws_disconnect(_request: Request, _exc: WebSocketDisconnect):
    return


if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=5000, reload=True)
