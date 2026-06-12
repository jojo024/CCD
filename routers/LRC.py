import asyncio
import csv
import logging
import os

# --- Configuration ---
LRC_HOST = "192.168.102.250"
LRC_PORT = 40001
CSV_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "CameraSetup.csv")
RECONNECT_DELAY = 5

# --- Logging ---
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s - %(message)s"
)

def load_camera_mapping():
    mapping = {}
    try:
        with open(CSV_PATH, newline='') as f:
            reader = csv.DictReader(f)
            for row in reader:
                dest_id = int(row["SDNO_DESTINATION_ID"])
                src_id = int(row["ROUTER ID"])
                mapping[(dest_id, src_id)] = {
                    "ip": row["URL"],
                    "controller": row["CONTROLLER"],
                    "camera": row["CAMERA"]
                }
        logging.info("Camera map loaded from CSV.")
    except Exception as e:
        logging.error(f"Failed to load CSV: {e}")
    return mapping

async def parse_lrc_message(line, camera_map):
    if not line.startswith("ROUTE"):
        return None

    try:
        parts = dict(p.split("=") for p in line.split()[1:])
        dest = int(parts.get("DEST", -1))
        src = int(parts.get("SOURCE", -1))
        level = int(parts.get("LEVEL", -1))

        key = (dest, src)
        if key not in camera_map:
            logging.debug(f"No mapping for DEST={dest}, SRC={src}")
            return None

        cam = camera_map[key]
        payload = {
            "ip": cam["ip"],
            "controller": cam["controller"],
            "camera": cam["camera"],
            "command": {
                "type": "scene",
                "action": "follow",
                "value": f"source_{src}"
            }
        }

        logging.info(f"Routing update: DEST={dest} <- SRC={src} → Yielding command for {cam['ip']}")
        return payload
    except Exception as e:
        logging.error(f"Failed to parse LRC message: {e}")
        return None

async def lrc_listener():
    while True:
        try:
            logging.info(f"Connecting to LRC at {LRC_HOST}:{LRC_PORT}")
            reader, writer = await asyncio.open_connection(LRC_HOST, LRC_PORT)
            writer.write(b"INIT CLIENT=CAMCTRL\n")
            await writer.drain()

            logging.info("Connected to LRC.")
            camera_map = load_camera_mapping()

            while True:
                data = await reader.readline()
                if not data:
                    raise ConnectionResetError("Connection closed")

                msg = data.decode().strip()
                payload = await parse_lrc_message(msg, camera_map)
                if payload:
                    yield payload

        except Exception as e:
            logging.error(f"LRC error: {e}")
            logging.info(f"Reconnecting in {RECONNECT_DELAY} seconds...")
            await asyncio.sleep(RECONNECT_DELAY)
