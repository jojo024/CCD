import csv
import os
import time
import asyncio
import aiofiles
from io import StringIO

import requests
from requests.auth import HTTPDigestAuth

from app.config import CSV_FILE, BASE_DIR
import app.state as state
from app.log import logger


def load_csv() -> None:
    state.location_map = {}
    try:
        with open(CSV_FILE, newline="") as csvfile:
            reader = csv.DictReader(csvfile)
            for row in reader:
                loc = row.get("LOCATION", "").strip()
                number = row.get("CAM NUMBER", "").strip()
                name = row.get("NAME", row.get("CAM NUMBER", "")).strip()
                ip = row.get("URL", "").strip()
                if loc and number and ip:
                    state.location_map.setdefault(loc, []).append({
                        "number": number,
                        "name": name,
                        "url": ip,
                    })
        logger.info(f"CSV loaded: {CSV_FILE}")
    except Exception as e:
        logger.exception(f"Failed to load CSV: {e}")


async def save_csv(rows: list) -> None:
    buffer = StringIO()
    writer = csv.writer(buffer)
    for row in rows:
        writer.writerow(row)
    async with aiofiles.open(CSV_FILE, mode="w", encoding="utf-8") as f:
        await f.write(buffer.getvalue())


def _fetch_with_retries(url: str, username: str, password: str, retries: int = 3, delay: int = 1):
    headers = {"Referer": f"http://{url.split('/')[2]}/admin/index.html"}
    auth = HTTPDigestAuth(username, password)
    session = requests.Session()
    for attempt in range(1, retries + 1):
        try:
            req = requests.Request("GET", url, headers=headers, auth=auth)
            prepared = session.prepare_request(req)
            response = session.send(prepared, timeout=10)
            if response.status_code == 200:
                return response
        except Exception as e:
            logger.warning(f"Fetch attempt {attempt} failed for {url}: {e}")
        time.sleep(delay)
    raise Exception(f"Failed to fetch {url} after {retries} attempts.")


def download_all_scenes(ip: str, username: str, password: str) -> None:
    scene_dir = os.path.join(BASE_DIR, "scenefiles")
    os.makedirs(scene_dir, exist_ok=True)
    model = "UnknownModel"

    for scene_num in range(1, 5):
        url = f"http://{ip}/cgi-bin/datadown?type={scene_num}"
        try:
            response = _fetch_with_retries(url, username, password)
            content = response.content.decode(errors="ignore")
            lines = content.strip().splitlines()
            if model == "UnknownModel" and lines:
                first_line = lines[0].strip()
                model = first_line.split()[0] if first_line else "UnknownModel"
            filename = f"{model}_CSettingScene{scene_num}.cs{scene_num}"
            filepath = os.path.join(scene_dir, filename)
            with open(filepath, "w") as f:
                f.write("\n".join(lines))
            logger.info(f"Scene saved: {filename}")
        except Exception as e:
            logger.error(f"Scene {scene_num} download failed for {ip}: {e}")


def upload_scene_to_camera(ip: str, username: str, password: str, scene_path: str):
    if not os.path.exists(scene_path):
        raise FileNotFoundError(scene_path)
    url = f"http://{ip}/cgi-bin/dataup"
    filename = os.path.basename(scene_path)
    with open(scene_path, "rb") as f:
        r = requests.post(
            url,
            files={"backupdata": (filename, f, "application/octet-stream")},
            auth=HTTPDigestAuth(username, password),
            timeout=15,
        )
    return r
