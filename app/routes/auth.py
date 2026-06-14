import os
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.requests import HTTPConnection

from app.config import STATIC_DIR

router = APIRouter()

_ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
_ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "12345")


def require_auth(request: HTTPConnection) -> None:
    """FastAPI dependency — raises 401 if session cookie is missing or invalid.
    HTTPConnection is the base class for both Request and WebSocket."""
    if not request.session.get("user"):
        raise HTTPException(status_code=401, detail="Not authenticated")


@router.get("/api/me")
async def me(request: Request):
    """Return the currently logged-in username, or null if not authenticated.
    Always 200 — the frontend uses the value to decide what to show."""
    return {"user": request.session.get("user")}


@router.get("/login")
async def serve_login():
    return FileResponse(os.path.join(STATIC_DIR, "login.html"))


@router.post("/login")
async def login(data: dict, request: Request):
    username = data.get("username")
    password = data.get("password")
    if username == _ADMIN_USERNAME and password == _ADMIN_PASSWORD:
        request.session["user"] = username
        return {"status": "logged in"}
    raise HTTPException(status_code=401, detail="Invalid credentials")


@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return {"status": "logged out"}
