import os
import csv
import io
import asyncio
import logging
import time
from datetime import datetime
from PIL import Image
from typing import Dict, List
from logging.handlers import RotatingFileHandler
import aiohttp
import uvicorn
from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from pydantic import BaseModel, Field
from fastapi.responses import JSONResponse, FileResponse
from requests.auth import HTTPDigestAuth
import requests
from io import StringIO

from router import route_command
from cameras import panasonic
from fastapi import FastAPI, Request, Form, UploadFile, File, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles 
from starlette.middleware.sessions import SessionMiddleware
from threading import Lock
from contextlib import asynccontextmanager
import aiofiles
from fastapi.responses import FileResponse
from requests.auth import HTTPDigestAuth
from datetime import datetime, timezone

from fastapi import FastAPI, WebSocket

from starlette.websockets import WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi import Request

from fastapi.middleware.cors import CORSMiddleware

status_clients = set()
log_clients = set()
last_sent_status = {}



# --------------------------------------------
# CONFIG
# --------------------------------------------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(__file__)
STATIC_DIR = os.path.join(BASE_DIR, "static")
CSV_FILE = os.path.join(BASE_DIR, "CameraSetup.csv")
SNAPSHOT_DIR = os.path.join(BASE_DIR, "snapshots")
LOG_DIR = os.path.join(SCRIPT_DIR, 'logs')
LOG_FILE = os.path.join(LOG_DIR, 'system.log')

os.makedirs(SNAPSHOT_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)
os.makedirs(SNAPSHOT_DIR, exist_ok=True)

connected_clients: set[WebSocket] = set()

# --------------------------------------------
# LOGGING
# --------------------------------------------

log_formatter = logging.Formatter("[%(asctime)s] [%(levelname)s] %(message)s")

file_handler = RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=3)
file_handler.setFormatter(log_formatter)

console_handler = logging.StreamHandler()
console_handler.setFormatter(log_formatter)

logger = logging.getLogger("uvicorn")
logger.setLevel(logging.INFO)
logger.handlers.clear() 
logger.addHandler(file_handler)
logger.addHandler(console_handler)

def log_event(action: str, details: str):
    entry = f"{datetime.now().isoformat()} | {action} | {details}"
    logger.info(entry)
    try:
        asyncio.get_running_loop().create_task(broadcast_log(entry))
    except RuntimeError:
        pass


def log_error(action: str, details: str):
    entry = f"{datetime.now().isoformat()} | {action} | {details}"
    logger.error(entry)
    try:
        asyncio.get_running_loop().create_task(broadcast_log(entry))
    except RuntimeError:
        pass


# --------------------------------------------
# STATE
# --------------------------------------------

location_map = {}
status_cache = {}
camera_status_cache = {}
status_lock = asyncio.Lock()
location_lock = asyncio.Lock()

# --------------------------------------------
# MODELS
# --------------------------------------------

class ControllerCommand(BaseModel):
    type: str
    action: str | None = None
    value: int | str | None = None

class CameraRequest(BaseModel):
    ip: str
    controller: str
    camera: str
    command: ControllerCommand

failure_counts = {}

async def async_ping_camera(session, ip):
    now = datetime.now().timestamp()
    async with status_lock:
        if ip in status_cache and now - status_cache[ip][1] < 10:
            return ip, status_cache[ip][0], status_cache[ip][2]  # include latency

    try:
        start = time.perf_counter()
        async with session.get(f"http://{ip}", timeout=1) as r:
            latency = int((time.perf_counter() - start) * 1000)
            status = "online" if r.status == 200 else "offline"
            async with status_lock:
                failure_counts[ip] = 0  # ✅ reset count on success
            return ip, status, latency
    except Exception:
        async with status_lock:
            failure_counts[ip] = failure_counts.get(ip, 0) + 1
            if failure_counts[ip] < 3:  # Allow 2 fails before marking offline
                return ip, "offline", None
        return ip, "offline", None


async def broadcast_status(status_data):
    payload = {"type": "status", "data": status_data}
    for ws in status_clients.copy():
        try:
            await ws.send_json({"type": "ping"})
            await ws.send_json(payload)
        except Exception:
            status_clients.discard(ws)


async def test_camera_command(ip):
    try:
        url = f"http://{ip}/cgi-bin/aw_cam?cmd=QSV&res=1"
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=3) as r:
                return r.status == 200
    except:
        return False

async def async_camera_status():
    global last_sent_status
    async with aiohttp.ClientSession() as session:
        tasks = [async_ping_camera(session, cam['url']) for cams in location_map.values() for cam in cams]
        results = await asyncio.gather(*tasks)

    ip_status = {}
    for ip, status, latency in results:
        camera_status_cache[ip] = {"status": status, "latency": latency}
        ip_status[ip] = camera_status_cache[ip]

    # Expand to all cameras, keyed by IP + number
    status_data = {}
    for loc, cams in location_map.items():
        for cam in cams:
            ip = cam["url"]
            number = cam["number"]
            key = ip
            status_data[key] = {
                "ip": ip,
                "number": number,
                "location": loc,
                "status": ip_status.get(ip, {}).get("status", "offline"),
                "latency": ip_status.get(ip, {}).get("latency", None),
                "format": cam.get("format", ""),
                "model": cam.get("model", "")
            }


    if status_data != last_sent_status:
        for ip, new_info in status_data.items():
            old_info = last_sent_status.get(ip)
            if old_info and new_info["status"] != old_info["status"]:
                log_event("CAMERA_STATUS_CHANGE", f"{ip} changed from {old_info['status']} to {new_info['status']}")
        await broadcast_status(status_data)
        last_sent_status = status_data

    return status_data

async def async_download_snapshot(ip):
    url = f"http://{ip}/cgi-bin/mjpeg?resolution=192x1080&quality=1"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=5) as resp:
                buffer = b''
                async for chunk in resp.content.iter_chunked(1024):
                    buffer += chunk
                    a = buffer.find(b'\xff\xd8')
                    b = buffer.find(b'\xff\xd9')
                    if a != -1 and b != -1:
                        jpg = buffer[a:b+2]
                        image = Image.open(io.BytesIO(jpg))
                        out_path = os.path.join(SNAPSHOT_DIR, f"{ip}.jpg")
                        image.save(out_path, "JPEG")
                        return out_path
    except Exception as e:
        log_event("SnapshotError", f"{ip} - {e}")
    return None

camera_info_cache = {}
CACHE_TTL = 3600  # seconds (1 hour)

async def fetch_camera_info(ip):
    model, title, version, format = "", "", "", ""
    now = datetime.now().timestamp()

    # Return from cache if available and fresh
    cached = camera_info_cache.get(ip)
    if cached and now - cached["timestamp"] < CACHE_TTL:
        return cached["model"], cached["title"], cached["version"], cached["format"]

    try:
        async with aiohttp.ClientSession() as session:
            # Try legacy camdata.html
            try:
                async with session.get(f"http://{ip}/live/camdata.html", timeout=1) as r:
                    if r.status == 200:
                        text = await r.text()
                        for line in text.splitlines():
                            if "OID:" in line:
                                model = line.split("OID:")[1].strip()
                            elif "TITLE:" in line:
                                title = line.split("TITLE:")[1].strip()
                            elif "OSA:87:" in line:
                                format = line.split("OSA:87:")[1].strip()
            except:
                pass

            # Try QSV for version
            try:
                async with session.get(f"http://{ip}/cgi-bin/aw_cam?cmd=QSV&res=1", timeout=1) as r:
                    if r.status == 200:
                        text = await r.text()
                        for line in text.splitlines():
                            if "OSV:" in line:
                                version = line.split("OSV:")[1].strip()
            except:
                pass

            # Try inquiry.cgi?inq=system for model/version
            try:
                async with session.get(f"http://{ip}/command/inquiry.cgi?inq=system", timeout=1) as r:
                    if r.status == 200:
                        text = await r.text()
                        for line in text.splitlines():
                            if "ModelName=" in line:
                                model = line.split("ModelName=")[1].strip()
                            elif "SoftVersion=" in line:
                                version = line.split("SoftVersion=")[1].strip()
            except:
                pass

            # Try inquiry.cgi?inq=network for title
            try:
                async with session.get(f"http://{ip}/command/inquiry.cgi?inq=network", timeout=1) as r:
                    if r.status == 200:
                        text = await r.text()
                        for line in text.splitlines():
                            if "CameraName=" in line:
                                title = line.split("CameraName=")[1].strip()
            except:
                pass

    except Exception as e:
        print(f"Error contacting camera {ip}: {e}")

    # Cache the result
    camera_info_cache[ip] = {
        "model": model,
        "title": title,
        "version": version,
        "format": format,
        "timestamp": now
    }

    return model, title, version, format


async def update_models():
    tasks = []
    for loc, cams in location_map.items():
        for cam in cams:
            tasks.append(fetch_camera_info(cam['url']))
    results = await asyncio.gather(*tasks)
    idx = 0
    for loc, cams in location_map.items():
        for cam in cams:
            cam['model'], cam['title'], cam['version'], cam['format'] = results[idx]
            idx += 1
    return {"status": "updated", "locations": location_map}

def load_csv():
    global location_map
    location_map = {}
    try:
        with open(CSV_FILE, newline='') as csvfile:
            reader = csv.DictReader(csvfile)
            for row in reader:
                loc = row.get("LOCATION", "").strip()
                number = row.get("CAM NUMBER", "").strip()
                name = row.get("NAME", row.get("CAM NUMBER", "")).strip()
                ip = row.get("URL", "").strip()
                if loc and number and ip:
                    number = row.get("CAM NUMBER", "").strip()
                    name = row.get("NAME", "").strip()
                    ip = row.get("URL", "").strip()

                    location_map.setdefault(loc, []).append({
                        "number": number,
                        "name": name,
                        "url": ip
                    })

        logger.info(f"CSV loaded successfully: {CSV_FILE}")
    except Exception as e:
        logger.exception(f"Failed to load CSV: {e}")

def fetch_with_retries(url, username, password, retries=3, delay=1):
    headers = {
        "Referer": f"http://{url.split('/')[2]}/admin/index.html"
    }

    auth = HTTPDigestAuth(username, password)
    session = requests.Session()

    for attempt in range(1, retries + 1):
        try:
            req = requests.Request('GET', url, headers=headers, auth=auth)
            prepared = session.prepare_request(req)

            print(f"\n🔁 Attempt {attempt}: {url}")
            print(f"{prepared.method} {prepared.url} HTTP/1.1")
            for k, v in prepared.headers.items():
                print(f"{k}: {v}")
            print("-" * 40)

            response = session.send(prepared, timeout=10)
            if response.status_code == 200:
                print("✅ Success!")
                return response
            else:
                print(f"❌ Status: {response.status_code}")
        except Exception as e:
            print(f"⚠️ Error: {e}")

        time.sleep(delay)

    raise Exception(f"❌ Failed to fetch {url} after {retries} attempts.")

def download_all_scenes(ip, username, password):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    scene_dir = os.path.join(script_dir, "scenefiles")
    os.makedirs(scene_dir, exist_ok=True)

    model = "UnknownModel"

    for scene_num in range(1, 5):
        url = f"http://{ip}/cgi-bin/datadown?type={scene_num}"
        try:
            response = fetch_with_retries(url, username, password)
            content = response.content.decode(errors='ignore')
            lines = content.strip().splitlines()

            # Infer model from first response only
            if model == "UnknownModel" and lines:
                first_line = lines[0].strip()
                model = first_line.split()[0] if first_line else "UnknownModel"

            ext = f".cs{scene_num}"
            filename = f"{model}_CSettingScene{scene_num}{ext}"
            filepath = os.path.join(scene_dir, filename)

            with open(filepath, "w") as f:
                f.write("\n".join(lines))

            print(f"✅ Saved: {filename}")
            print(f"📂 Scene file saved in: {scene_dir}")

        except Exception as e:
            print(f"❌ Scene {scene_num} failed: {e}")

def upload_scene_to_camera(ip, username, password, scene_path):
    url = f"http://{ip}/cgi-bin/dataup"

    if not os.path.exists(scene_path):
        raise FileNotFoundError(scene_path)

    filename = os.path.basename(scene_path)

    with open(scene_path, "rb") as f:
        files = {
            "backupdata": (filename, f, "application/octet-stream")
        }

        r = requests.post(
            url,
            files=files,
            auth=HTTPDigestAuth(username, password),
            timeout=15
        )

    return r


async def periodic_status_update():
    while True:
        await async_camera_status()
        await asyncio.sleep(10)

@asynccontextmanager
async def lifespan(app: FastAPI):
    load_csv()
    asyncio.create_task(periodic_status_update())
    yield


# --- FastAPI setup ---
app = FastAPI(title="Camera Control Dashboard", version="1.0", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key="super_secret_key")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Or list of your frontend URLs
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# --------------------------------------------
# ROUTES
# -------------------------------------------


@app.post("/apply_scene_settings")
async def apply_scene_settings(data: dict):
    scene_num        = data.get("scene", 1)
    username         = data.get("username", "")
    password         = data.get("password", "")
    custom_commands  = data.get("commands")   # list of {endpoint, cmd, label} from UI
 
    if scene_num not in (1, 2, 3):
        raise HTTPException(status_code=400, detail="scene must be 1, 2, or 3")
 
    # Hardcoded defaults (used only when no commands are sent from the UI)
    DEFAULT_COMMANDS = [
        ("aw_cam", "ORS:0",        "Iris Mode = Manual"),
        ("aw_cam", "OSJ:03:0",     "Shutter Mode = Off"),
        ("aw_cam", "OGU:08",       "Gain = 0dB"),
        ("aw_cam", "OSD:69:03",    "AGC Max Gain = 18dB"),
        ("aw_cam", "OFT:0",        "ND Filter = Through"),
        ("aw_cam", "OAW:9",        "WB Mode = VAR"),
        ("aw_cam", "OSI:20:00FA0:0", "Colour Temp = 4000K"),
        ("aw_cam", "OSJ:0C:0",     "AWB Gain Offset = Off"),
        ("aw_cam", "ODT:0",        "Detail = Off"),
        ("aw_cam", "OSE:72:0",     "Gamma Mode = HD"),
        ("aw_cam", "OSE:33:0",     "DRS = Off"),
        ("aw_cam", "OSI:40:0",     "HLG Knee = Off"),
        ("aw_cam", "OSA:2E:0",     "White Clip = Off"),
        ("aw_cam", "OSD:3A:01",    "DNR = Low"),
        ("aw_ptz", "%23D61" if scene_num == 2 else "%23D60", "Day/Night"),
    ]
 
    # Normalise: custom_commands is [{endpoint, cmd, label}], defaults are (ep, cmd, label) tuples
    if custom_commands:
        commands = [(c["endpoint"], c["cmd"], c.get("label", c["cmd"])) for c in custom_commands]
    else:
        commands = DEFAULT_COMMANDS
 
    results = {}
    auth    = aiohttp.BasicAuth(username, password) if username else None
    timeout = aiohttp.ClientTimeout(total=3)
 
    async with aiohttp.ClientSession() as session:
        for loc, cams in location_map.items():
            for cam in cams:
                ip     = cam["url"]
                number = cam.get("number", "?")
 
                if camera_status_cache.get(ip, {}).get("status") != "online":
                    results[ip] = {"number": number, "status": "skipped (offline)"}
                    continue
 
                cmd_log, failed = [], False
 
                for endpoint, val, label in commands:
                    url = f"http://{ip}/cgi-bin/{endpoint}?cmd={val}&res=1"
                    try:
                        async with session.get(url, auth=auth, timeout=timeout) as r:
                            ok = r.status == 200
                            cmd_log.append({"cmd": val, "label": label, "ok": ok, "status": r.status})
                            if not ok: failed = True
                    except Exception as e:
                        cmd_log.append({"cmd": val, "label": label, "ok": False, "error": str(e)})
                        failed = True
 
                # Always activate the scene slot at the end
                xsf_url = f"http://{ip}/cgi-bin/aw_cam?cmd=XSF:{scene_num}&res=1"
                try:
                    async with session.get(xsf_url, auth=auth, timeout=timeout) as r:
                        ok = r.status == 200
                        cmd_log.append({"cmd": f"XSF:{scene_num}", "label": f"Activate scene {scene_num}", "ok": ok})
                        if not ok: failed = True
                except Exception as e:
                    cmd_log.append({"cmd": f"XSF:{scene_num}", "label": "Activate scene", "ok": False, "error": str(e)})
                    failed = True
 
                results[ip] = {
                    "number":   number,
                    "location": loc,
                    "status":   "partial" if failed else "ok",
                    "commands": cmd_log,
                }
                log_event("APPLY_SCENE", f"{ip} scene{scene_num} {'partial' if failed else 'ok'}")
 
    await update_models()
    all_ok = all(v["status"] == "ok" for v in results.values() if v["status"] != "skipped (offline)")
    return {"status": "success" if all_ok else "partial", "scene": scene_num, "cameras": results}
 
@app.get("/", response_class=FileResponse)
async def serve_index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))

@app.get("/heatmap", response_class=HTMLResponse)
async def serve_heatmap():
    return FileResponse(os.path.join(STATIC_DIR, "heatmap.html"))

@app.get("/camera_status")
async def camera_status():
    return camera_status_cache

@app.get("/snapshot/{ip}")
async def get_snapshot(ip: str):
    out_path = await async_download_snapshot(ip)
    if out_path and os.path.exists(out_path):
        return FileResponse(out_path, media_type="image/jpeg")
    raise HTTPException(status_code=503, detail="Snapshot unavailable")

@app.get("/locations")
async def get_locations():
    return location_map

@app.get("/update_models")
async def update_models_route():
    return await update_models()

@app.post("/camera/control")
async def camera_control(req: CameraRequest):
    result = await route_command(req.model_dump())
    if result.get("status") == "success":
        # Log important camera commands
        if req.command.action == "scene":
            log_event("SceneChange", f"{req.ip} set scene {req.command.value}")
        elif req.command.action == "name":
            log_event("NameChange", f"{req.ip} changed name to {req.command.value}")
        return result
    raise HTTPException(status_code=400, detail=result)

@app.post("/send_scene")
async def send_scene(data: dict):
    scene_file = data.get("scene_file")
    targets = data.get("targets", [])
    failures = []

    async with aiohttp.ClientSession() as session:
        for ip in targets:
            try:
                url = f"http://{ip}/cgi-bin/aw_cam?cmd=XSF:{scene_file}&res=1"
                async with session.get(url, timeout=2) as r:
                    log_event("SEND_SCENE", f"{ip} -> XSF:{scene_file} Status: {r.status}")
                    if r.status != 200:
                        failures.append(ip)
            except Exception as e:
                log_error("SEND_SCENE_FAIL", f"{ip} error {str(e)}")
                failures.append(ip)

    await update_models()

    if failures:
        return JSONResponse(content={"status": "partial", "failed": failures}, status_code=207)
    return {"status": "success"}

@app.post("/update_name")
async def update_name(data: dict):
    username = data.get("username")
    password = data.get("password")
    targets = data.get("targets", [])

    if not username or not password:
        log_event("UPDATE_NAME_FAIL", "Missing credentials")
        raise HTTPException(status_code=400, detail="Username and password required")

    failures = []
    for entry in targets:
        ip = entry.get("url")
        name = entry.get("name")
        url = f"http://{ip}/cgi-bin/set_basic?cam_title={name}"
        try:
            r = requests.get(url, auth=HTTPDigestAuth(username, password), timeout=2)
            log_event("UPDATE_NAME", f"{ip} -> Name: {name} Status: {r.status_code}")
            if r.status_code != 200:
                failures.append(ip)
        except Exception as e:
            log_event("UPDATE_NAME_FAIL", f"{ip} error {str(e)}")
            failures.append(ip)

    await update_models()

    if failures:
        return JSONResponse(content={"status": "partial", "failed": failures}, status_code=207)
    return {"status": "success"}

@app.post("/sync_time")
async def sync_time_with_auth(data: dict):
    username = data.get("username")
    password = data.get("password")

    if not username or not password:
        raise HTTPException(status_code=400, detail="Missing username or password")

    # Optional: refresh status cache (skip this if too slow)
    await async_camera_status()

    now = datetime.now().astimezone()
    offset_minutes = int(now.utcoffset().total_seconds() // 60)
    timezone_code = (offset_minutes // 30) + 24

    payload = {
        "date_hour": now.hour,
        "date_min": now.minute,
        "date_sec": now.second,
        "date_year": now.year,
        "date_month": now.month,
        "date_day": now.day,
        "timezone": timezone_code
    }

    failures = []
    synced = []

    for cams in location_map.values():
        for cam in cams:
            ip = cam["url"]

            if camera_status_cache.get(ip, {}).get("status") != "online":
                print(f"[SKIP] {ip} is offline")
                continue

            model = cam.get("model", "generic").lower()

            if "AW-UE150" in model or "AW-UE70" in model:
                url = f"http://{ip}/cgi-bin/date_time"
                cam_payload = payload
            elif "AW-HE130" in model or "AW-HR140" in model:
                url = f"http://{ip}/cgi-bin/set_basic"
                cam_payload = {
                    "set_hour": now.hour,
                    "set_minute": now.minute,
                    "set_second": now.second,
                    "set_year": now.year,
                    "set_month": now.month,
                    "set_day": now.day,
                    "timezone": timezone_code,
                    "set_time": 1
                }
            elif "FR7" in model:
                weekday = (now.weekday() + 1) % 7 + 1
                time_str = now.strftime(f"%y%m%d%H%M%S{weekday}")

                cam_payload = {
                    "Time": time_str,
                    #"GmTime": time_str,
                    "TimeZone": timezone_code
                }

                url = f"http://{ip}/command/datetime.cgi"
                
            else:
                url = f"http://{ip}/cgi-bin/date_time"
                cam_payload = payload

            print(f"[TIME SYNC] Sending to {ip}")
            print(f"URL: {url}")
            print(f"Payload: {cam_payload}")

            try:
                r = requests.post(url, data=cam_payload, auth=HTTPDigestAuth(username, password), timeout=3)
                if r.status_code != 200:
                    log_error("TIME_SYNC_FAIL", f"{ip} status {r.status_code}")
                    failures.append(ip)
                else:
                    log_event("TIME_SYNC", f"{ip} time set to {now.isoformat()} with TZ={timezone_code}")
                    synced.append(ip)
            except Exception as e:
                log_error("TIME_SYNC_ERROR", f"{ip} error {str(e)}")
                failures.append(ip)

    result = {"status": "success" if not failures else "partial", "synced": synced}
    if failures:
        result["failed"] = failures
        return JSONResponse(content=result, status_code=207)

    return result

@app.get("/camera_settings", response_class=HTMLResponse)
async def serve_camera_settings():
    return FileResponse(os.path.join(STATIC_DIR, "settings.html"))

@app.get("/get_camera_status")
async def get_camera_status():
    cameras = []

    for cams in location_map.values():
        for cam in cams:
            ip = cam["url"]
            cameras.append({
                "number": cam.get("number", "?"),
                "ip": ip,
                "format": cam.get("format", "").upper(),
                "status": camera_status_cache.get(ip, "offline")
            })

    return {"cameras": cameras}

format_hex_map = {
    "720/59.94p": "01", "720/50p": "02", "1080/59.94i": "04", "1080/50i": "05",
    "1080/29.97psF": "07", "1080/25psF": "08", "1080/23.98psF": "0A",
    "1080/59.94p": "10", "1080/50p": "11", "1080/29.97p": "14", "1080/25p": "15",
    "1080/23.98p (over 59.94i/p)": "16", "2160/29.97p": "17", "2160/25p": "18",
    "2160/59.94p": "19", "2160/50p": "1A", "2160/23.98p": "1B", "2160/24p": "21",
    "1080/24p": "22", "1080/23.98p": "23"
}

freq_domain_map = {
        "01": "0", "04": "0", "07": "0", "0A": "0", "10": "0", "14": "0", "16": "0", "17": "0", "19": "0", "1B": "0",
        "02": "1", "05": "1", "08": "1", "11": "1", "15": "1", "18": "1", "1A": "1",
        "21": "2", "22": "2", "23": "3"
}

@app.post("/update_camera_frequency")
async def update_camera_frequency(data: dict):

    format_name = data.get("format")
    username = data.get("username")
    password = data.get("password")

    hex_val = format_hex_map.get(format_name)
    if not hex_val:
        raise HTTPException(status_code=400, detail="Invalid format name")

    target_domain = freq_domain_map.get(hex_val.upper(), "")
    rebooting = []

    for cams in location_map.values():
        for cam in cams:
            ip = cam["url"]
            if camera_status_cache.get(ip) != "online":
                continue
            current_format = cam.get("format", "").replace("0x", "").upper().zfill(2)
            current_domain = freq_domain_map.get(current_format, "")

            if current_domain != target_domain:
                try:
                    url = f"http://{ip}/cgi-bin/aw_cam?cmd=OSE:77:{target_domain}&res=1"
                    r = requests.get(url, auth=HTTPDigestAuth(username, password), timeout=5)
                    if r.status_code == 200:
                        rebooting.append(ip)
                        log_event("FREQ_SWITCH", f"{ip} -> domain {target_domain}")
                except Exception as e:
                    log_error("FREQ_SWITCH_FAIL", f"{ip} -> {str(e)}")

    return {"rebooting": rebooting}

@app.post("/apply_camera_format")
async def apply_camera_format(data: dict):
    format_name = data.get("format")
    username = data.get("username")
    password = data.get("password")

    if not format_name or format_name not in format_hex_map:
        raise HTTPException(status_code=400, detail="Invalid format")

    hex_value = format_hex_map[format_name].upper()
    required_domain = freq_domain_map.get(hex_value)

    updated, already_correct, failed = [], [], []
    seen_ips = set()

    for cams in location_map.values():
        for cam in cams:
            ip = cam["url"]
            number = cam.get("number")

            if ip in seen_ips:
                continue
            seen_ips.add(ip)

            if camera_status_cache.get(ip, {}).get("status") != "online":
                continue

            try:
                # Fetch current format
                r = requests.get(f"http://{ip}/cgi-bin/aw_cam?cmd=QSA:87&res=1", auth=HTTPDigestAuth(username, password), timeout=5)
                if r.status_code != 200:
                    failed.append(f"{number} ({ip}) - format query failed")
                    continue

                current_hex = ""
                for line in r.text.strip().splitlines():
                    if "OSA:87:" in line:
                        current_hex = line.split("OSA:87:")[-1].strip().upper().zfill(2)
                        break

                current_domain = freq_domain_map.get(current_hex)
                
                # Check frequency domain mismatch
                if current_domain != required_domain:
                    freq_url = f"http://{ip}/cgi-bin/aw_cam?cmd=OSE:77:{required_domain}&res=1"
                    r = requests.get(freq_url, auth=HTTPDigestAuth(username, password), timeout=10)
                    if r.status_code != 200:
                        failed.append(f"{number} ({ip}) - freq switch failed")
                        continue
                    await asyncio.sleep(20)

                # Set format if needed
                if current_hex != hex_value:
                    set_url = f"http://{ip}/cgi-bin/aw_cam?cmd=OSA:87:{hex_value}&res=1"
                    r = requests.get(set_url, auth=HTTPDigestAuth(username, password), timeout=10)
                    if r.status_code != 200:
                        failed.append(f"{number} ({ip}) - format set failed")
                        continue
                    await asyncio.sleep(1)

                # Re-verify format
                r = requests.get(f"http://{ip}/cgi-bin/aw_cam?cmd=QSA:87&res=1", auth=HTTPDigestAuth(username, password), timeout=5)
                if r.status_code != 200:
                    failed.append(f"{number} ({ip}) - recheck failed")
                    continue

                new_hex = ""
                for line in r.text.strip().splitlines():
                    if "OSA:87:" in line:
                        new_hex = line.split("OSA:87:")[-1].strip().upper().zfill(2)
                        break

                if new_hex == hex_value:
                    updated.append(f"{number} ({ip})")
                    cam["format"] = hex_value
                elif new_hex == current_hex:
                    already_correct.append(f"{number} ({ip})")
                else:
                    failed.append(f"{number} ({ip}) - still {new_hex}, expected {hex_value}")

            except Exception as e:
                failed.append(f"{number} ({ip}) - exception: {str(e)}")

    camera_info_cache.clear()
    await update_models()
    await async_camera_status()

    return {
        "updated": updated,
        "already_correct": already_correct,
        "failed": failed
    }

@app.post("/refresh_camera_info")
async def refresh_camera_info():
    await update_models()
    return {"status": "ok"}

@app.post("/copy_scenes")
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
    
@app.post("/upload_scene")
async def upload_scene(data: dict):

    username = data.get("username")
    password = data.get("password")
    scene_file = data.get("scene_file")
    targets = data.get("targets", [])

    scene_path = os.path.join("scenefiles", scene_file)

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
            log_error("SCENE_UPLOAD_FAIL", f"{ip} -> {str(e)}")
            failed.append({"ip": ip, "error": str(e)})

    if failed and success:
        return JSONResponse({"status": "partial", "success": success, "failed": failed}, status_code=207)

    if failed:
        return JSONResponse({"status": "failed", "failed": failed}, status_code=502)

    return {"status": "success", "uploaded_to": success}

    
@app.post("/upload_csv")
async def upload_csv(file: UploadFile = File(...)):
    if not file.filename.endswith('.csv'):
        raise HTTPException(status_code=400, detail="Invalid file type")
    try:
        contents = await file.read()
        with open(CSV_FILE, "wb") as f:
            f.write(contents)
        load_csv()
        await update_models()
        return {"status": "CSV uploaded and processed"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/get_csv")
async def get_csv():
    return FileResponse(
        CSV_FILE,
        media_type="text/csv",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0"
        }
    )

@app.get('/view_log', response_class=HTMLResponse)
def view_log():
    try:
        with open(LOG_FILE, 'r') as f:
            content = f.read()
        return f"<pre style='white-space: pre-wrap; word-wrap: break-word; padding: 1em; background: #111; color: #eee;'>{content}</pre>"
    except FileNotFoundError:
        return "<p>Log file not found.</p>"

@app.get("/download_log")
async def download_log():
    return FileResponse(LOG_FILE, media_type="text/plain", filename="system.log")

@app.post("/clear_log")
async def clear_log():
    open(LOG_FILE, 'w').close()
    log_event("CLEAR_LOG", "Log cleared")
    return {"status": "Log cleared"}

@app.get("/edit_csv", response_class=HTMLResponse)
async def serve_edit_csv():
    return FileResponse(os.path.join(STATIC_DIR, "edit.html"))

@app.post("/edit_csv")
async def save_edited_csv(data: dict):
    import aiofiles
    try:
        rows = data.get("rows", [])
        if not rows or not all(isinstance(row, list) for row in rows):
            raise ValueError("Invalid data format")

        # Use csv.writer on an in-memory string
        buffer = StringIO()
        writer = csv.writer(buffer)
        for row in rows:
            writer.writerow(row)

        # Write the entire CSV string to file
        async with aiofiles.open(CSV_FILE, mode='w', encoding='utf-8') as f:
            await f.write(buffer.getvalue())

        load_csv()
        await update_models()
        return {"status": "saved"}
    except Exception as e:
        return JSONResponse(content={"error": str(e)}, status_code=500)

@app.post("/login")
async def login(data: dict, request: Request):
    username = data.get("username")
    password = data.get("password")
    if username == "admin" and password == "12345": 
        request.session["user"] = username
        return {"status": "logged in"}
    return {"error": "Invalid credentials"}, 401

@app.websocket("/ws/logs")
async def log_websocket(websocket: WebSocket):
    await websocket.accept()
    log_clients.add(websocket)

    try:
        while True:
            await websocket.receive_text()
    except Exception:
        log_clients.discard(websocket)


async def broadcast_log(message: str):
    for ws in log_clients.copy():
        try:
            await ws.send_text(message)
        except Exception:
            log_clients.discard(ws)


@app.post("/lrc_route")
async def trigger_lrc(payload: dict):
    from .router import route_command
    result = await route_command(payload)
    return result

@app.exception_handler(WebSocketDisconnect)
async def websocket_disconnect_handler(request: Request, exc: WebSocketDisconnect):
    return

@app.websocket("/ws/status")
async def ws_status(websocket: WebSocket):
    await websocket.accept()
    status_clients.add(websocket)

    snapshot = {
        cam["url"]: {
            "ip": cam["url"],
            "number": cam.get("number", "?"),
            "status": camera_status_cache.get(cam["url"], {}).get("status", "offline"),
            "latency": camera_status_cache.get(cam["url"], {}).get("latency", None),
            "format": camera_info_cache.get(cam["url"], {}).get("format", cam.get("format", "")),
            "model": cam.get("model", "")
        }
        for loc in location_map.values()
        for cam in loc
    }

    await websocket.send_json({"type": "status", "data": snapshot})

    try:
        while True:
            await websocket.receive_text()
    except:
        status_clients.discard(websocket)

@app.exception_handler(WebSocketDisconnect)
async def websocket_disconnect_handler(request: Request, exc: WebSocketDisconnect):
    return


if __name__ == '__main__':
    load_csv()
    uvicorn.run("main:app", host="127.0.0.1", port=5000, reload=True)