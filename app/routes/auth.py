import os
from fastapi import APIRouter, Request

router = APIRouter()

_ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
_ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "12345")


@router.post("/login")
async def login(data: dict, request: Request):
    username = data.get("username")
    password = data.get("password")
    if username == _ADMIN_USERNAME and password == _ADMIN_PASSWORD:
        request.session["user"] = username
        return {"status": "logged in"}
    return {"error": "Invalid credentials"}, 401


@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return {"status": "logged out"}
