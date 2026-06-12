import asyncio
from datetime import datetime

import app.state as state
from app.cameras import get_driver
from app.config import CAMERA_STATUS_TTL, CAMERA_INFO_TTL, CAMERA_POLL_INTERVAL, FAILURE_THRESHOLD
from app.log import log_event


async def _poll_camera(ip: str, camera_type: str) -> tuple[str, str, int | None]:
    """
    Ping one camera, respect the short-TTL status cache, and track failure counts.
    Returns (ip, status_str, latency_ms).
    """
    import time
    now = datetime.now().timestamp()

    async with state.status_lock:
        cached = state.status_cache.get(ip)
        if cached and now - cached[1] < CAMERA_STATUS_TTL:
            return ip, cached[0], cached[2]

    try:
        driver = get_driver(camera_type)
    except ValueError:
        return ip, "offline", None

    online, latency = await driver.ping(ip)
    status = "online" if online else "offline"

    async with state.status_lock:
        if online:
            state.failure_counts[ip] = 0
            state.status_cache[ip] = (status, now, latency)
        else:
            count = state.failure_counts.get(ip, 0) + 1
            state.failure_counts[ip] = count
            if count < FAILURE_THRESHOLD:
                return ip, "offline", None
            state.status_cache[ip] = (status, now, latency)

    return ip, status, latency


async def broadcast_status(status_data: dict) -> None:
    payload = {"type": "status", "data": status_data}
    for ws in state.status_clients.copy():
        try:
            await ws.send_json({"type": "ping"})
            await ws.send_json(payload)
        except Exception:
            state.status_clients.discard(ws)


async def fetch_camera_info(ip: str, camera_type: str = "panasonic") -> tuple[str, str, str, str]:
    """
    Returns (model, title, version, fmt). Caches results for CAMERA_INFO_TTL seconds.
    Uses the driver for the actual HTTP calls so camera-type-specific logic is encapsulated.
    """
    now = datetime.now().timestamp()
    cached = state.camera_info_cache.get(ip)
    if cached and now - cached["timestamp"] < CAMERA_INFO_TTL:
        return cached["model"], cached["title"], cached["version"], cached["format"]

    try:
        driver = get_driver(camera_type)
        info = await driver.get_info(ip)
    except Exception as e:
        log_event("CameraInfoError", f"{ip} - {e}")
        info_model, info_title, info_version, info_fmt = "", "", "", ""
    else:
        info_model, info_title, info_version, info_fmt = info.model, info.title, info.version, info.fmt

    state.camera_info_cache[ip] = {
        "model": info_model, "title": info_title,
        "version": info_version, "format": info_fmt,
        "timestamp": now,
    }
    return info_model, info_title, info_version, info_fmt


async def update_models() -> dict:
    """Refresh cached model/version/format for every camera in location_map."""
    tasks = [
        fetch_camera_info(cam["url"], cam.get("camera_type", "panasonic"))
        for cams in state.location_map.values()
        for cam in cams
    ]
    results = await asyncio.gather(*tasks)
    idx = 0
    for cams in state.location_map.values():
        for cam in cams:
            cam["model"], cam["title"], cam["version"], cam["format"] = results[idx]
            idx += 1
    return {"status": "updated", "locations": state.location_map}


async def async_camera_status() -> dict:
    """Poll all cameras, update caches, broadcast changes over WebSocket."""
    tasks = [
        _poll_camera(cam["url"], cam.get("camera_type", "panasonic"))
        for cams in state.location_map.values()
        for cam in cams
    ]
    results = await asyncio.gather(*tasks)

    for ip, status, latency in results:
        state.camera_status_cache[ip] = {"status": status, "latency": latency}

    status_data: dict = {}
    for loc, cams in state.location_map.items():
        for cam in cams:
            ip = cam["url"]
            status_data[ip] = {
                "ip": ip,
                "number": cam["number"],
                "location": loc,
                "status": state.camera_status_cache.get(ip, {}).get("status", "offline"),
                "latency": state.camera_status_cache.get(ip, {}).get("latency"),
                "format": cam.get("format", ""),
                "model": cam.get("model", ""),
            }

    if status_data != state.last_sent_status:
        for ip, new_info in status_data.items():
            old_info = state.last_sent_status.get(ip)
            if old_info and new_info["status"] != old_info["status"]:
                log_event(
                    "CAMERA_STATUS_CHANGE",
                    f"{ip} changed from {old_info['status']} to {new_info['status']}",
                )
        await broadcast_status(status_data)
        state.last_sent_status = status_data

    return status_data


async def periodic_status_update() -> None:
    while True:
        await async_camera_status()
        await asyncio.sleep(CAMERA_POLL_INTERVAL)
