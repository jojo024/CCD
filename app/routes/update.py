"""
Update-check and self-update API.

Endpoints
---------
GET  /api/health          — unauthenticated health probe; includes running version
                            so the frontend can detect when a restarted server is
                            serving the new binary.
GET  /api/version         — current + latest version info (requires auth).
POST /api/update/check    — force an immediate GitHub release check (requires auth).
POST /api/update/apply    — download, verify, swap binary, relaunch (admin only).
                            Returns 200 immediately; the actual restart happens
                            ~1.5 s later so the response can flush first.
"""

from fastapi import APIRouter, Depends, HTTPException

from app.routes.auth import require_admin, require_auth
from app.services import updater
from app.version import VERSION, can_self_update

router = APIRouter()


@router.get("/api/health")
async def health():
    return {"status": "ok", "version": VERSION}


@router.get("/api/version", dependencies=[Depends(require_auth)])
async def get_version():
    return updater.get_status()


@router.post("/api/update/check", dependencies=[Depends(require_auth)])
async def check_update():
    return await updater.check()


@router.post("/api/update/apply", dependencies=[Depends(require_admin)])
async def apply_update():
    if not can_self_update():
        raise HTTPException(
            status_code=400,
            detail=(
                "Self-update is only available in a packaged release build. "
                "In dev or Docker deployments, update manually."
            ),
        )
    try:
        await updater.apply()
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Update failed: {exc}")
    return {
        "status": "updating",
        "message": "Update applied. The server is restarting — the page will reload automatically.",
    }
