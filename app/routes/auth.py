"""
Authentication and user management routes.

Two roles:
  admin — full access to all pages and API operations; allowed_pages is ignored
  user  — can only access pages listed in their allowed_pages JSON array

The env-var admin (ADMIN_USERNAME / ADMIN_PASSWORD) is seeded into the User
table on first startup via seed_admin_user().  Subsequent logins for all users
are checked against the DB.  Passwords are stored as PBKDF2-HMAC-SHA256 hashes.

Per-user page access is controlled via the allowed_pages JSON field.
require_page("page_id") is a dependency factory — use it on any page or API
route to restrict access to users who have that page in their allowed list
(or who are admin).

Endpoints:
  GET  /login           — login page
  POST /login           — authenticate, set session cookie
  GET  /logout          — clear session
  GET  /api/me          — current user, role, allowed_pages (always 200)
  GET  /users           — user management page (admin only)
  GET  /api/users       — list users (admin only)
  POST /api/users       — create user (admin only)
  PUT  /api/users/{id}  — update role / password / allowed_pages (admin only)
  DELETE /api/users/{id}— delete user (admin only)
"""

import hashlib
import json
import os
import secrets
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel
from sqlmodel import select
from starlette.requests import HTTPConnection

from app.config import STATIC_DIR
from app.db import get_session
from app.db_models import User
from app.log import log_event, logger

router = APIRouter()

_ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
_ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "12345")

# Ordered list of all grantable pages: (page_id, display_label)
AVAILABLE_PAGES: list[tuple[str, str]] = [
    ("dashboard",       "Dashboard"),
    ("heatmap",         "Heatmap"),
    ("snapshots",       "Snapshots"),
    ("monitoring",      "Monitoring"),
    ("camera_settings", "Panasonic PTZ"),
    ("edit_csv",        "Inventory / Settings"),
    ("scene_settings",  "Scenes"),
    ("discovery",       "Discovery"),
    ("routing",         "Routing"),
    ("bmd",             "BMD"),
]

DEFAULT_PAGES: list[str] = ["dashboard", "heatmap", "monitoring"]


# ── Password utilities ────────────────────────────────────────────────────────

def _hash_password(password: str, salt: Optional[bytes] = None) -> str:
    if salt is None:
        salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 260_000)
    return salt.hex() + ":" + dk.hex()


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, dk_hex = stored.split(":", 1)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 260_000)
        return secrets.compare_digest(dk.hex(), dk_hex)
    except Exception:
        return False


def seed_admin_user() -> None:
    """Ensure the env-var admin exists in the User table with role 'admin'.
    Idempotent — safe to call on every startup."""
    with get_session() as session:
        existing = session.exec(select(User).where(User.username == _ADMIN_USERNAME)).first()
        if not existing:
            session.add(User(
                username=_ADMIN_USERNAME,
                password_hash=_hash_password(_ADMIN_PASSWORD),
                role="admin",
                allowed_pages=json.dumps([p for p, _ in AVAILABLE_PAGES]),
            ))
            session.commit()
            logger.info(f"Seeded admin user '{_ADMIN_USERNAME}' from environment")


# ── Session helpers ───────────────────────────────────────────────────────────

def _resolve_role(request: HTTPConnection) -> str:
    """Return the role for the current session, looking up DB if not cached."""
    role = request.session.get("role")
    if role:
        return role
    user = request.session.get("user")
    if not user:
        return ""
    with get_session() as session:
        db_user = session.exec(select(User).where(User.username == user)).first()
    resolved = db_user.role if db_user else "user"
    request.session["role"] = resolved
    return resolved


def _resolve_allowed_pages(request: HTTPConnection) -> list[str]:
    """Return allowed page IDs for the current user.
    Admins get all pages; non-admins get their allowed_pages list from DB."""
    if _resolve_role(request) == "admin":
        return [p for p, _ in AVAILABLE_PAGES]
    cached = request.session.get("allowed_pages")
    if cached is not None:
        return cached if isinstance(cached, list) else json.loads(cached)
    user = request.session.get("user")
    if not user:
        return []
    with get_session() as session:
        db_user = session.exec(select(User).where(User.username == user)).first()
    pages = json.loads(db_user.allowed_pages) if db_user and db_user.allowed_pages else DEFAULT_PAGES
    request.session["allowed_pages"] = pages
    return pages


# ── Auth dependencies ─────────────────────────────────────────────────────────

def require_auth(request: HTTPConnection) -> None:
    """Raises 401 if session cookie is missing or invalid.
    HTTPConnection is the base class for both Request and WebSocket."""
    if not request.session.get("user"):
        raise HTTPException(status_code=401, detail="Not authenticated")


def require_admin(request: HTTPConnection) -> None:
    """Raises 401 if not logged in, 403 if not admin."""
    if not request.session.get("user"):
        raise HTTPException(status_code=401, detail="Not authenticated")
    if _resolve_role(request) != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")


def require_page(page_id: str) -> Callable:
    """Dependency factory — raises 403 if the user does not have page_id in
    their allowed_pages list (admins always pass)."""
    def _dep(request: HTTPConnection) -> None:
        if not request.session.get("user"):
            raise HTTPException(status_code=401, detail="Not authenticated")
        if page_id not in _resolve_allowed_pages(request):
            raise HTTPException(status_code=403, detail=f"Access to '{page_id}' is not permitted")
    return _dep


# ── Core auth routes ──────────────────────────────────────────────────────────

@router.get("/api/me")
async def me(request: Request):
    """Return current user, role, and allowed_pages. Always 200."""
    user = request.session.get("user")
    if not user:
        return {"user": None, "role": None, "allowed_pages": None}
    return {
        "user": user,
        "role": _resolve_role(request),
        "allowed_pages": _resolve_allowed_pages(request),
    }


@router.get("/login")
async def serve_login():
    return FileResponse(os.path.join(STATIC_DIR, "login.html"))


@router.post("/login")
async def login(data: dict, request: Request):
    username = data.get("username", "")
    password = data.get("password", "")
    with get_session() as session:
        db_user = session.exec(select(User).where(User.username == username)).first()
    if db_user and _verify_password(password, db_user.password_hash):
        request.session["user"] = username
        request.session["role"] = db_user.role
        request.session["allowed_pages"] = json.loads(db_user.allowed_pages) if db_user.allowed_pages else DEFAULT_PAGES
        log_event("AUTH", f"Login: {username} (role={db_user.role})")
        return {"status": "logged in", "role": db_user.role}
    raise HTTPException(status_code=401, detail="Invalid credentials")


@router.get("/logout")
async def logout(request: Request):
    user = request.session.get("user")
    request.session.clear()
    if user:
        log_event("AUTH", f"Logout: {user}")
    return {"status": "logged out"}


# ── User management page ──────────────────────────────────────────────────────

@router.get("/users")
async def serve_users(request: Request):
    """User management page — admin only. Non-admins are redirected to dashboard."""
    if _resolve_role(request) != "admin":
        return RedirectResponse("/", status_code=302)
    return FileResponse(os.path.join(STATIC_DIR, "users.html"))


# ── User CRUD API (admin only) ────────────────────────────────────────────────

@router.get("/api/users", dependencies=[Depends(require_admin)])
def list_users():
    with get_session() as session:
        users = session.exec(select(User)).all()
        return [
            {
                "id": u.id,
                "username": u.username,
                "role": u.role,
                "allowed_pages": json.loads(u.allowed_pages) if u.allowed_pages else DEFAULT_PAGES,
            }
            for u in users
        ]


@router.get("/api/pages", dependencies=[Depends(require_auth)])
def list_available_pages():
    """Return the full list of grantable pages — used by the users.html UI."""
    return [{"id": p, "label": label} for p, label in AVAILABLE_PAGES]


class _UserCreatePayload(BaseModel):
    username: str
    password: str
    role: str = "user"
    allowed_pages: list[str] = DEFAULT_PAGES


@router.post("/api/users", status_code=201, dependencies=[Depends(require_admin)])
def create_user(payload: _UserCreatePayload):
    if payload.role not in ("admin", "user"):
        raise HTTPException(status_code=400, detail="role must be 'admin' or 'user'")
    if not payload.username.strip():
        raise HTTPException(status_code=400, detail="username is required")
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="password must be at least 6 characters")
    valid_pages = {p for p, _ in AVAILABLE_PAGES}
    pages = [p for p in payload.allowed_pages if p in valid_pages]
    with get_session() as session:
        if session.exec(select(User).where(User.username == payload.username)).first():
            raise HTTPException(status_code=409, detail="Username already exists")
        session.add(User(
            username=payload.username.strip(),
            password_hash=_hash_password(payload.password),
            role=payload.role,
            allowed_pages=json.dumps(pages),
        ))
        session.commit()
    log_event("AUTH", f"User created: {payload.username!r} (role={payload.role})")
    return {"status": "created"}


class _UserUpdatePayload(BaseModel):
    role: Optional[str] = None
    password: Optional[str] = None
    allowed_pages: Optional[list[str]] = None


@router.put("/api/users/{user_id}", dependencies=[Depends(require_admin)])
def update_user(user_id: int, payload: _UserUpdatePayload):
    if payload.role is not None and payload.role not in ("admin", "user"):
        raise HTTPException(status_code=400, detail="role must be 'admin' or 'user'")
    if payload.password is not None and len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="password must be at least 6 characters")
    with get_session() as session:
        user = session.get(User, user_id)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        if payload.role is not None:
            if user.role == "admin" and payload.role != "admin":
                admin_count = len(session.exec(select(User).where(User.role == "admin")).all())
                if admin_count <= 1:
                    raise HTTPException(status_code=400, detail="Cannot demote the last admin")
            user.role = payload.role
        if payload.password:
            user.password_hash = _hash_password(payload.password)
        if payload.allowed_pages is not None:
            valid_pages = {p for p, _ in AVAILABLE_PAGES}
            user.allowed_pages = json.dumps([p for p in payload.allowed_pages if p in valid_pages])
        session.add(user)
        session.commit()
        username = user.username
    log_event("AUTH", f"User updated: {username!r}")
    return {"status": "updated"}


@router.delete("/api/users/{user_id}", dependencies=[Depends(require_admin)])
def delete_user(user_id: int, request: Request):
    with get_session() as session:
        user = session.get(User, user_id)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        if user.username == request.session.get("user"):
            raise HTTPException(status_code=400, detail="Cannot delete your own account")
        if user.role == "admin":
            admin_count = len(session.exec(select(User).where(User.role == "admin")).all())
            if admin_count <= 1:
                raise HTTPException(status_code=400, detail="Cannot delete the last admin")
        username = user.username
        session.delete(user)
        session.commit()
    log_event("AUTH", f"User deleted: {username!r}")
    return {"status": "deleted"}
