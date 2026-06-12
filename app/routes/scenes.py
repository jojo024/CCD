import asyncio
import os
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
import aiohttp

import app.state as state
from app.config import BASE_DIR
from app.log import log_event, log_error
from app.services.status import update_models
from app.services.inventory import download_all_scenes, upload_scene_to_camera

router = APIRouter()

_DEFAULT_SCENE_COMMANDS = [
    ("aw_cam", "ORS:0",          "Iris Mode = Manual"),
    ("aw_cam", "OSJ:03:0",       "Shutter Mode = Off"),
    ("aw_cam", "OGU:08",         "Gain = 0dB"),
    ("aw_cam", "OSD:69:03",      "AGC Max Gain = 18dB"),
    ("aw_cam", "OFT:0",          "ND Filter = Through"),
    ("aw_cam", "OAW:9",          "WB Mode = VAR"),
    ("aw_cam", "OSI:20:00FA0:0", "Colour Temp = 4000K"),
    ("aw_cam", "OSJ:0C:0",       "AWB Gain Offset = Off"),
    ("aw_cam", "ODT:0",          "Detail = Off"),
    ("aw_cam", "OSE:72:0",       "Gamma Mode = HD"),
    ("aw_cam", "OSE:33:0",       "DRS = Off"),
    ("aw_cam", "OSI:40:0",       "HLG Knee = Off"),
    ("aw_cam", "OSA:2E:0",       "White Clip = Off"),
    ("aw_cam", "OSD:3A:01",      "DNR = Low"),
]


@router.post("/apply_scene_settings")
async def apply_scene_settings(data: dict):
    scene_num = data.get("scene", 1)
    username = data.get("username", "")
    password = data.get("password", "")
    custom_commands = data.get("commands")

    if scene_num not in (1, 2, 3):
        raise HTTPException(status_code=400, detail="scene must be 1, 2, or 3")

    if custom_commands:
        commands = [(c["endpoint"], c["cmd"], c.get("label", c["cmd"])) for c in custom_commands]
    else:
        day_night = ("aw_ptz", "%23D61" if scene_num == 2 else "%23D60", "Day/Night")
        commands = _DEFAULT_SCENE_COMMANDS + [day_night]

    results = {}
    auth = aiohttp.BasicAuth(username, password) if username else None
    timeout = aiohttp.ClientTimeout(total=3)

    async with aiohttp.ClientSession() as session:
        for loc, cams in state.location_map.items():
            for cam in cams:
                ip = cam["url"]
                number = cam.get("number", "?")

                if state.camera_status_cache.get(ip, {}).get("status") != "online":
                    results[ip] = {"number": number, "status": "skipped (offline)"}
                    continue

                cmd_log, failed = [], False

                for endpoint, val, label in commands:
                    url = f"http://{ip}/cgi-bin/{endpoint}?cmd={val}&res=1"
                    try:
                        async with session.get(url, auth=auth, timeout=timeout) as r:
                            ok = r.status == 200
                            cmd_log.append({"cmd": val, "label": label, "ok": ok, "status": r.status})
                            if not ok:
                                failed = True
                    except Exception as e:
                        cmd_log.append({"cmd": val, "label": label, "ok": False, "error": str(e)})
                        failed = True

                xsf_url = f"http://{ip}/cgi-bin/aw_cam?cmd=XSF:{scene_num}&res=1"
                try:
                    async with session.get(xsf_url, auth=auth, timeout=timeout) as r:
                        ok = r.status == 200
                        cmd_log.append({"cmd": f"XSF:{scene_num}", "label": f"Activate scene {scene_num}", "ok": ok})
                        if not ok:
                            failed = True
                except Exception as e:
                    cmd_log.append({"cmd": f"XSF:{scene_num}", "label": "Activate scene", "ok": False, "error": str(e)})
                    failed = True

                results[ip] = {
                    "number": number,
                    "location": loc,
                    "status": "partial" if failed else "ok",
                    "commands": cmd_log,
                }
                log_event("APPLY_SCENE", f"{ip} scene{scene_num} {'partial' if failed else 'ok'}")

    await update_models()
    all_ok = all(v["status"] == "ok" for v in results.values() if v["status"] != "skipped (offline)")
    return {"status": "success" if all_ok else "partial", "scene": scene_num, "cameras": results}


@router.post("/send_scene")
async def send_scene(data: dict):
    scene_file = data.get("scene_file")
    targets = data.get("targets", [])
    failures = []

    async with aiohttp.ClientSession() as session:
        for ip in targets:
            try:
                url = f"http://{ip}/cgi-bin/aw_cam?cmd=XSF:{scene_file}&res=1"
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=2)) as r:
                    log_event("SEND_SCENE", f"{ip} -> XSF:{scene_file} Status: {r.status}")
                    if r.status != 200:
                        failures.append(ip)
            except Exception as e:
                log_error("SEND_SCENE_FAIL", f"{ip} error {e}")
                failures.append(ip)

    await update_models()
    if failures:
        return JSONResponse(content={"status": "partial", "failed": failures}, status_code=207)
    return {"status": "success"}


@router.post("/copy_scenes")
async def copy_scenes(request: Request):
    data = await request.json()
    ip = data.get("ip")
    username = data.get("username")
    password = data.get("password")

    if not all([ip, username, password]):
        return JSONResponse(content={"error": "Missing input fields"}, status_code=400)

    try:
        download_all_scenes(ip, username, password)
        return JSONResponse(status_code=200, content={"message": "Scenes copied successfully."})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


@router.post("/upload_scene")
async def upload_scene(data: dict):
    username = data.get("username")
    password = data.get("password")
    scene_file = data.get("scene_file")
    targets = data.get("targets", [])

    scene_path = os.path.join(BASE_DIR, "scenefiles", scene_file)
    failed = []
    success = []

    for ip in targets:
        try:
            r = await asyncio.to_thread(upload_scene_to_camera, ip, username, password, scene_path)
            log_event("SCENE_UPLOAD", f"{ip} <- {scene_file} ({r.status_code})")
            if r.status_code == 200:
                success.append(ip)
            else:
                failed.append({"ip": ip, "status": r.status_code, "body": r.text[:200]})
        except Exception as e:
            log_error("SCENE_UPLOAD_FAIL", f"{ip} -> {e}")
            failed.append({"ip": ip, "error": str(e)})

    if failed and success:
        return JSONResponse({"status": "partial", "success": success, "failed": failed}, status_code=207)
    if failed:
        return JSONResponse({"status": "failed", "failed": failed}, status_code=502)
    return {"status": "success", "uploaded_to": success}
