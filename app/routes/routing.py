"""
Routing protocol management endpoints.

GET  /api/routing/status             — crosspoint state + connection status
GET  /api/routing/settings           — SW-P08 / Ember+ / TSL configuration
PUT  /api/routing/settings           — update configuration (rebuilds in-memory maps)
POST /api/routing/take               — send a crosspoint take (SW-P08 or Ember+)
POST /api/routing/swp08/interrogate  — request matrix state for one destination
GET  /api/routing/tally              — current tally state per camera
DELETE /api/routing/tally            — clear all tally state
GET  /api/routing                    — serve routing.html UI page
"""

import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from sqlmodel import select
import os

from app.config import STATIC_DIR
from app.db import get_session
from app.db_models import AppSetting
from app.log import log_event
import app.state as state
from app.services import swp08 as swp08_svc
from app.services import emberplus as emberplus_svc
from app.services import tsl as tsl_svc

router = APIRouter(prefix="/api/routing")

_SETTING_KEYS = {
    # SW-P08
    "swp08_enabled", "swp08_host", "swp08_port", "swp08_level",
    # Ember+
    "emberplus_enabled", "emberplus_host", "emberplus_port", "emberplus_path",
    # TSL
    "tsl_enabled", "tsl_port", "tsl_pgm_bit", "tsl_pvw_bit",
    # Maps (JSON strings)
    "router_source_map",   # matrix source# → camera IP {"1":"192.168.1.101"}
    "tally_address_map",   # TSL address → camera IP {"1":"192.168.1.101"}
}


def _load_settings() -> dict:
    with get_session() as session:
        rows = session.exec(select(AppSetting)).all()
        return {r.key: r.value for r in rows}


def _rebuild_maps(settings: dict) -> None:
    """Parse both address-map JSON blobs into live state dicts."""
    try:
        raw = settings.get("router_source_map", "{}")
        state.router_source_map = {int(k): v for k, v in json.loads(raw).items()}
    except Exception:
        pass

    try:
        raw = settings.get("tally_address_map", "{}")
        state.tally_address_map = {int(k): v for k, v in json.loads(raw).items()}
    except Exception:
        pass


# ── Status ────────────────────────────────────────────────────────────────────

@router.get("/status")
def routing_status():
    return {
        "connections": {
            **state.routing_connected,
            "tsl": tsl_svc.is_listening(),
        },
        "crosspoints": {
            f"lvl{lvl}/dst{dst}": src
            for (lvl, dst), src in state.crosspoint_map.items()
        },
        "source_map": state.router_source_map,
    }


@router.get("/tally")
def tally_status():
    """Return current tally state for all tracked addresses."""
    return state.tally_state


@router.delete("/tally")
def clear_tally():
    """Clear all tally state (useful after a switcher restart)."""
    state.tally_state.clear()
    return {"status": "cleared"}


# ── Settings ──────────────────────────────────────────────────────────────────

@router.get("/settings")
def get_settings():
    return _load_settings()


@router.put("/settings")
def update_settings(data: dict):
    with get_session() as session:
        for key, value in data.items():
            if key not in _SETTING_KEYS:
                continue
            row = session.get(AppSetting, key)
            if row:
                row.value = str(value)
            else:
                row = AppSetting(key=key, value=str(value))
            session.add(row)
        session.commit()
    _rebuild_maps(_load_settings())
    return {"status": "saved"}


# ── Commands ──────────────────────────────────────────────────────────────────

@router.post("/take")
async def take(data: dict):
    """
    Route a source to a destination.

    Body: { "protocol": "swp08"|"emberplus", "level": 0, "source": 1, "dest": 2 }
    """
    protocol = (data.get("protocol") or "swp08").lower()
    try:
        level  = int(data["level"])
        source = int(data["source"])
        dest   = int(data["dest"])
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=f"Invalid field: {e}")

    if protocol == "swp08":
        ok = await swp08_svc.take(level, source, dest)
    elif protocol == "emberplus":
        ok = await emberplus_svc.take(level, source, dest)
    else:
        raise HTTPException(status_code=400, detail=f"Unknown protocol: {protocol!r}")

    if not ok:
        raise HTTPException(status_code=503, detail=f"{protocol} is not connected")

    log_event("ROUTING_TAKE", f"{protocol}: level={level} src={source} → dst={dest}")
    return {"status": "sent", "protocol": protocol, "level": level, "source": source, "dest": dest}


@router.post("/swp08/interrogate")
async def swp08_interrogate(data: dict):
    """Request the current source for one destination from the SW-P08 matrix."""
    try:
        level = int(data.get("level", 0))
        dest  = int(data["dest"])
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=f"Invalid field: {e}")

    ok = await swp08_svc.interrogate(level, dest)
    if not ok:
        raise HTTPException(status_code=503, detail="SW-P08 is not connected")
    return {"status": "sent", "level": level, "dest": dest}
