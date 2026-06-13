"""
SKAARHOJ RawPanel TCP server.

Listens for SKAARHOJ UniSketch TCP Client connections (port 9923).
The panel is the TCP client; CCD is the server.

Protocol (from documentation/DC_SKAARHOJ_RawPanel.pdf):
  Connection: panel connects → sends "list\\n" → CCD replies "ActivePanel=1\\n"
  Keepalive:  panel sends "ping\\n" → CCD replies "ack\\n"

  Panel → Server:
    HWC#N=Down       button N pressed
    HWC#N=Up         button N released
    HWC#N=PPPP       encoder N pulsed (signed int, number of steps)
    HWC#N=AAAA       analog value N (0–65535 normalised to 0.0–1.0)

  Server → Panel:
    HWC#N=CC         LED colour for hardware component N
                     0=off  1=dimmed  2=default colour  65535=white
                     Colour integers: see RawPanel spec
    HWCt#N=Title\\tLabel   display text for HWC N (tab-separated title + label)
    ActivePanel=1          activates the panel (send once on connect)
    ping                   keepalive from server (panel replies "ack")

HWC→action map stored in AppSetting "rawpanel_hwc_map" as JSON:
  {
    "1": {"action": "ptz_home",    "ip": "192.168.1.101"},
    "2": {"action": "scene_recall", "value": 1, "ip": "192.168.1.101"},
    "3": {"action": "bulk_home"}
  }

Supported actions:
  ptz_home      — send PTZ home to a camera
  scene_recall  — recall scene N on a camera (requires "value": N)
  bulk_home     — home all active non-maintenance cameras
"""

import asyncio
import json

import app.state as state
from app.log import logger

DEFAULT_PORT = 9923
RECONNECT_DELAY = 5.0

# Colour constants (see RawPanel spec)
COLOR_OFF   = 0
COLOR_DIM   = 1
COLOR_ON    = 2
COLOR_WHITE = 65535
COLOR_RED   = 2      # most panels show button's assigned colour; use 2 for active

_clients: set[asyncio.StreamWriter] = set()


def _load_hwc_map() -> dict[int, dict]:
    from sqlmodel import select as sql_select
    from app.db import get_session
    from app.db_models import AppSetting
    try:
        with get_session() as session:
            row = session.get(AppSetting, "rawpanel_hwc_map")
            if row and row.value:
                return {int(k): v for k, v in json.loads(row.value).items()}
    except Exception as e:
        logger.warning(f"rawpanel: failed to load hwc_map: {e}")
    return {}


async def _send(writer: asyncio.StreamWriter, msg: str) -> None:
    try:
        writer.write((msg + "\n").encode())
        await writer.drain()
    except Exception:
        pass


async def _dispatch_action(action_cfg: dict, writer: asyncio.StreamWriter, hwc: int) -> None:
    action = action_cfg.get("action", "")
    ip     = action_cfg.get("ip", "")
    value  = action_cfg.get("value")

    try:
        if action == "ptz_home" and ip:
            from app.command_dispatcher import route_command
            cam_type = next(
                (cam.get("camera_type", "panasonic")
                 for cams in state.location_map.values()
                 for cam in cams if cam["url"] == ip),
                "panasonic",
            )
            await route_command({"ip": ip, "controller": cam_type, "camera": cam_type,
                                 "command": {"type": "move", "action": "home"}})
            await _send(writer, f"HWC#{hwc}={COLOR_WHITE}")

        elif action == "scene_recall" and ip and value is not None:
            from app.command_dispatcher import route_command
            cam_type = next(
                (cam.get("camera_type", "panasonic")
                 for cams in state.location_map.values()
                 for cam in cams if cam["url"] == ip),
                "panasonic",
            )
            await route_command({"ip": ip, "controller": cam_type, "camera": cam_type,
                                 "command": {"type": "scene", "action": "recall", "value": value}})
            await _send(writer, f"HWC#{hwc}={COLOR_WHITE}")

        elif action == "bulk_home":
            from app.command_dispatcher import route_command
            tasks = [
                route_command({"ip": cam["url"],
                               "controller": cam.get("camera_type", "panasonic"),
                               "camera": cam.get("camera_type", "panasonic"),
                               "command": {"type": "move", "action": "home"}})
                for cams in state.location_map.values()
                for cam in cams
                if state.camera_status_cache.get(cam["url"], {}).get("status") == "online"
                and not cam.get("maintenance")
            ]
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            await _send(writer, f"HWC#{hwc}={COLOR_WHITE}")

        else:
            logger.warning(f"rawpanel: unknown action {action!r} for HWC#{hwc}")

    except Exception as e:
        logger.warning(f"rawpanel: action {action!r} HWC#{hwc} failed: {e}")


async def _handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    addr = writer.get_extra_info("peername")
    logger.info(f"rawpanel: panel connected from {addr}")
    _clients.add(writer)

    try:
        await _send(writer, "ActivePanel=1")

        async for raw_line in reader:
            line = raw_line.decode(errors="replace").strip()
            if not line:
                continue

            if line == "ping":
                await _send(writer, "ack")
                continue

            if line == "list":
                await _send(writer, "ActivePanel=1")
                continue

            # HWC#N=Down / HWC#N=Up / HWC#N=PPPP
            if line.startswith("HWC#"):
                try:
                    hwc_str, val_str = line[4:].split("=", 1)
                    hwc = int(hwc_str)
                except ValueError:
                    continue

                if val_str == "Down":
                    hwc_map = _load_hwc_map()
                    if hwc in hwc_map:
                        asyncio.create_task(_dispatch_action(hwc_map[hwc], writer, hwc))
                    else:
                        logger.debug(f"rawpanel: HWC#{hwc} pressed (no mapping)")

    except asyncio.IncompleteReadError:
        pass
    except Exception as e:
        logger.warning(f"rawpanel: client error {addr}: {e}")
    finally:
        _clients.discard(writer)
        writer.close()
        logger.info(f"rawpanel: panel disconnected from {addr}")


async def run(port: int = DEFAULT_PORT) -> None:
    """
    Start the RawPanel TCP server and listen for panel connections.
    Intended as a background asyncio task from main.py lifespan.
    """
    try:
        server = await asyncio.start_server(_handle_client, "0.0.0.0", port)
        logger.info(f"rawpanel: listening on TCP :{port}")
        async with server:
            await server.serve_forever()
    except asyncio.CancelledError:
        pass
    except OSError as e:
        logger.error(f"rawpanel: failed to bind :{port}: {e}")


async def send_to_all(msg: str) -> None:
    """Broadcast a message to all connected panels (e.g. colour update)."""
    for writer in list(_clients):
        await _send(writer, msg)


def is_running() -> bool:
    return True  # task-level; caller checks if task exists
