import os
import asyncio
import requests
from requests.auth import HTTPDigestAuth

from fastapi import APIRouter, HTTPException, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from starlette.websockets import WebSocketDisconnect

import app.state as state
from app.config import STATIC_DIR
from app.models import CameraRequest
from app.log import log_event
from app.services.status import update_models, async_camera_status
from app.services.snapshot import async_download_snapshot
from command_dispatcher import route_command

router = APIRouter()


@router.get("/")
async def serve_index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@router.get("/heatmap")
async def serve_heatmap():
    return FileResponse(os.path.join(STATIC_DIR, "heatmap.html"))


@router.get("/locations")
async def get_locations():
    return state.location_map


@router.get("/camera_status")
async def camera_status():
    return state.camera_status_cache


@router.get("/get_camera_status")
async def get_camera_status():
    cameras = []
    for cams in state.location_map.values():
        for cam in cams:
            ip = cam["url"]
            cameras.append({
                "number": cam.get("number", "?"),
                "ip": ip,
                "format": cam.get("format", "").upper(),
                "status": state.camera_status_cache.get(ip, {}).get("status", "offline"),
            })
    return {"cameras": cameras}


@router.get("/update_models")
async def update_models_route():
    return await update_models()


@router.post("/refresh_camera_info")
async def refresh_camera_info():
    await update_models()
    return {"status": "ok"}


@router.get("/snapshot/{ip}")
async def get_snapshot(ip: str):
    out_path = await async_download_snapshot(ip)
    if out_path and os.path.exists(out_path):
        return FileResponse(out_path, media_type="image/jpeg")
    raise HTTPException(status_code=503, detail="Snapshot unavailable")


@router.post("/camera/control")
async def camera_control(req: CameraRequest):
    result = await route_command(req.model_dump())
    if result.get("status") == "success":
        if req.command.action == "scene":
            log_event("SceneChange", f"{req.ip} set scene {req.command.value}")
        elif req.command.action == "name":
            log_event("NameChange", f"{req.ip} changed name to {req.command.value}")
        return result
    raise HTTPException(status_code=400, detail=result)


@router.post("/update_name")
async def update_name(data: dict):
    username = data.get("username")
    password = data.get("password")
    targets = data.get("targets", [])

    if not username or not password:
        raise HTTPException(status_code=400, detail="Username and password required")

    failures = []
    auth = HTTPDigestAuth(username, password)

    async def _rename(entry: dict) -> str | None:
        ip = entry.get("url")
        name = entry.get("name")
        url = f"http://{ip}/cgi-bin/set_basic?cam_title={name}"
        try:
            r = await asyncio.to_thread(requests.get, url, auth=auth, timeout=2)
            log_event("UPDATE_NAME", f"{ip} -> Name: {name} Status: {r.status_code}")
            return ip if r.status_code != 200 else None
        except Exception as e:
            log_event("UPDATE_NAME_FAIL", f"{ip} error {e}")
            return ip

    results = await asyncio.gather(*[_rename(t) for t in targets])
    failures = [ip for ip in results if ip]

    await update_models()
    if failures:
        return JSONResponse(content={"status": "partial", "failed": failures}, status_code=207)
    return {"status": "success"}


@router.post("/lrc_route")
async def trigger_lrc(payload: dict):
    result = await route_command(payload)
    return result


@router.post("/api/cameras/bulk/command")
async def bulk_command(data: dict):
    """
    Send the same command to multiple cameras concurrently.

    Body: {
      "ips":        ["192.168.1.101", ...],
      "controller": "panasonic",
      "camera":     "panasonic",
      "command":    {"type": "scene", "action": "recall", "value": 1}
    }
    Returns per-IP success/failure map.
    """
    ips        = data.get("ips", [])
    controller = data.get("controller", "panasonic")
    camera     = data.get("camera", "panasonic")
    command    = data.get("command", {})

    if not ips or not command:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="ips and command are required")

    async def _send(ip: str) -> tuple[str, dict]:
        payload = {"ip": ip, "controller": controller, "camera": camera, "command": command}
        result = await route_command(payload)
        return ip, result

    results = await asyncio.gather(*[_send(ip) for ip in ips], return_exceptions=True)

    output: dict = {}
    for item in results:
        if isinstance(item, Exception):
            output[str(item)] = {"error": str(item)}
        else:
            ip, result = item
            output[ip] = result

    log_event("BULK_COMMAND", f"{len(ips)} cameras — {command}")
    return {"results": output, "sent_to": len(ips)}


@router.websocket("/ws/status")
async def ws_status(websocket: WebSocket):
    await websocket.accept()
    state.status_clients.add(websocket)

    snapshot = {
        cam["url"]: {
            "ip": cam["url"],
            "number": cam.get("number", "?"),
            "status": state.camera_status_cache.get(cam["url"], {}).get("status", "offline"),
            "latency": state.camera_status_cache.get(cam["url"], {}).get("latency"),
            "format": state.camera_info_cache.get(cam["url"], {}).get("format", cam.get("format", "")),
            "model": cam.get("model", ""),
        }
        for loc in state.location_map.values()
        for cam in loc
    }
    await websocket.send_json({"type": "status", "data": snapshot})

    try:
        while True:
            await websocket.receive_text()
    except Exception:
        state.status_clients.discard(websocket)


@router.websocket("/ws/logs")
async def log_websocket(websocket: WebSocket):
    await websocket.accept()
    state.log_clients.add(websocket)
    try:
        while True:
            await websocket.receive_text()
    except Exception:
        state.log_clients.discard(websocket)
