import asyncio
import time
from datetime import datetime
import aiohttp

import app.state as state
from app.config import CAMERA_STATUS_TTL, CAMERA_INFO_TTL, CAMERA_POLL_INTERVAL, FAILURE_THRESHOLD
from app.log import log_event


async def _ping_camera(session: aiohttp.ClientSession, ip: str) -> tuple[str, str, int | None]:
    now = datetime.now().timestamp()
    async with state.status_lock:
        cached = state.status_cache.get(ip)
        if cached and now - cached[1] < CAMERA_STATUS_TTL:
            return ip, cached[0], cached[2]

    try:
        start = time.perf_counter()
        async with session.get(f"http://{ip}", timeout=aiohttp.ClientTimeout(total=1)) as r:
            latency = int((time.perf_counter() - start) * 1000)
            status = "online" if r.status == 200 else "offline"
            async with state.status_lock:
                state.failure_counts[ip] = 0
            return ip, status, latency
    except Exception:
        async with state.status_lock:
            state.failure_counts[ip] = state.failure_counts.get(ip, 0) + 1
            if state.failure_counts[ip] < FAILURE_THRESHOLD:
                return ip, "offline", None
        return ip, "offline", None


async def broadcast_status(status_data: dict) -> None:
    payload = {"type": "status", "data": status_data}
    for ws in state.status_clients.copy():
        try:
            await ws.send_json({"type": "ping"})
            await ws.send_json(payload)
        except Exception:
            state.status_clients.discard(ws)


async def fetch_camera_info(ip: str) -> tuple[str, str, str, str]:
    model, title, version, fmt = "", "", "", ""
    now = datetime.now().timestamp()

    cached = state.camera_info_cache.get(ip)
    if cached and now - cached["timestamp"] < CAMERA_INFO_TTL:
        return cached["model"], cached["title"], cached["version"], cached["format"]

    try:
        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(f"http://{ip}/live/camdata.html", timeout=aiohttp.ClientTimeout(total=1)) as r:
                    if r.status == 200:
                        for line in (await r.text()).splitlines():
                            if "OID:" in line:
                                model = line.split("OID:")[1].strip()
                            elif "TITLE:" in line:
                                title = line.split("TITLE:")[1].strip()
                            elif "OSA:87:" in line:
                                fmt = line.split("OSA:87:")[1].strip()
            except Exception:
                pass

            try:
                async with session.get(f"http://{ip}/cgi-bin/aw_cam?cmd=QSV&res=1", timeout=aiohttp.ClientTimeout(total=1)) as r:
                    if r.status == 200:
                        for line in (await r.text()).splitlines():
                            if "OSV:" in line:
                                version = line.split("OSV:")[1].strip()
            except Exception:
                pass

            try:
                async with session.get(f"http://{ip}/command/inquiry.cgi?inq=system", timeout=aiohttp.ClientTimeout(total=1)) as r:
                    if r.status == 200:
                        for line in (await r.text()).splitlines():
                            if "ModelName=" in line:
                                model = line.split("ModelName=")[1].strip()
                            elif "SoftVersion=" in line:
                                version = line.split("SoftVersion=")[1].strip()
            except Exception:
                pass

            try:
                async with session.get(f"http://{ip}/command/inquiry.cgi?inq=network", timeout=aiohttp.ClientTimeout(total=1)) as r:
                    if r.status == 200:
                        for line in (await r.text()).splitlines():
                            if "CameraName=" in line:
                                title = line.split("CameraName=")[1].strip()
            except Exception:
                pass

    except Exception as e:
        log_event("CameraInfoError", f"{ip} - {e}")

    state.camera_info_cache[ip] = {
        "model": model, "title": title, "version": version,
        "format": fmt, "timestamp": now,
    }
    return model, title, version, fmt


async def update_models() -> dict:
    tasks = [
        fetch_camera_info(cam["url"])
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
    async with aiohttp.ClientSession() as session:
        tasks = [
            _ping_camera(session, cam["url"])
            for cams in state.location_map.values()
            for cam in cams
        ]
        results = await asyncio.gather(*tasks)

    ip_status: dict = {}
    for ip, status, latency in results:
        state.camera_status_cache[ip] = {"status": status, "latency": latency}
        ip_status[ip] = state.camera_status_cache[ip]

    status_data: dict = {}
    for loc, cams in state.location_map.items():
        for cam in cams:
            ip = cam["url"]
            status_data[ip] = {
                "ip": ip,
                "number": cam["number"],
                "location": loc,
                "status": ip_status.get(ip, {}).get("status", "offline"),
                "latency": ip_status.get(ip, {}).get("latency"),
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
