"""
Camera status polling service.

Improvements over baseline:
  B — Adaptive polling: a separate 2s loop hammers offline cameras so recovery
      is detected in <2s instead of up to 10s.
  C — CameraEvent writes: every online/offline transition is persisted to the DB.
  D — Delta broadcast: WebSocket sends only changed entries, not the full fleet.
  A — Alert fire: webhook fired on every transition via app/services/alerts.py.
"""

import asyncio
import json
import time as _time
from datetime import datetime

import app.state as state
from app.cameras import get_driver
from app.config import CAMERA_STATUS_TTL, CAMERA_INFO_TTL, CAMERA_POLL_INTERVAL, FAILURE_THRESHOLD
from app.log import log_event

# Error polling is non-critical — poll each camera at most once per 5 minutes,
# and query at most 3 cameras per status cycle to stagger network load.
_ERROR_POLL_TTL = 300.0
_ERROR_POLL_BATCH = 3
_error_poll_ts: dict[str, float] = {}

# BMD recording/drive status — poll once per minute, 2 cameras per cycle.
_BMD_POLL_TTL = 60.0
_BMD_POLL_BATCH = 2
_bmd_poll_ts: dict[str, float] = {}


# ── Event persistence ─────────────────────────────────────────────────────────

def _write_event(ip: str, event_type: str, extra: dict | None = None) -> None:
    """Persist a camera state transition to CameraEvent. Synchronous — SQLite is fast."""
    from app.db import get_session
    from app.db_models import CameraEvent
    try:
        with get_session() as session:
            session.add(CameraEvent(
                ip=ip,
                event_type=event_type,
                ts=_time.time(),
                extra=json.dumps(extra or {}),
            ))
            session.commit()
    except Exception as e:
        log_event("EVENT_WRITE_ERROR", f"{ip} {event_type}: {e}")


# ── Core poll ─────────────────────────────────────────────────────────────────

async def _poll_camera(
    ip: str,
    camera_type: str,
    bypass_cache: bool = False,
) -> tuple[str, str, int | None]:
    """
    Ping one camera and update caches.
    bypass_cache=True skips the TTL check — used by the fast recovery loop.
    Returns (ip, status_str, latency_ms).
    """
    now = datetime.now().timestamp()

    if not bypass_cache:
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


# ── Broadcast (D: delta only) ─────────────────────────────────────────────────

async def broadcast_status(status_data: dict, delta_only: bool = False) -> None:
    """
    Send status to all connected WebSocket clients.
    When delta_only=True, only entries that differ from last_sent_status are sent.
    A ping is always sent every cycle so clients can detect a stale connection.
    New connections always receive the full snapshot (handled in ws_status handler).
    """
    clients = state.status_clients.copy()
    if not clients:
        return

    if delta_only:
        payload_data = {
            ip: data
            for ip, data in status_data.items()
            if data != state.last_sent_status.get(ip)
        }
    else:
        payload_data = status_data

    async def _send(ws):
        await ws.send_json({"type": "ping"})
        if payload_data:
            await ws.send_json({"type": "status", "data": payload_data})

    results = await asyncio.gather(*[_send(ws) for ws in clients], return_exceptions=True)
    for ws, result in zip(clients, results):
        if isinstance(result, Exception):
            state.status_clients.discard(ws)


# ── Info fetch ────────────────────────────────────────────────────────────────

async def fetch_camera_info(ip: str, camera_type: str = "panasonic") -> tuple[str, str, str, str]:
    """Returns (model, title, version, fmt). Caches for CAMERA_INFO_TTL seconds."""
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


# ── Full poll cycle ───────────────────────────────────────────────────────────

_POLL_BATCH_SIZE = 15
_POLL_BATCH_DELAY = 0.5  # seconds between batches — smooths switch load


async def async_camera_status() -> dict:
    """Poll all cameras in staggered batches, update caches, broadcast delta."""
    all_cams = [
        (cam["url"], cam.get("camera_type", "panasonic"))
        for cams in state.location_map.values()
        for cam in cams
    ]
    results = []
    for i in range(0, len(all_cams), _POLL_BATCH_SIZE):
        batch = all_cams[i : i + _POLL_BATCH_SIZE]
        batch_results = await asyncio.gather(
            *[_poll_camera(ip, ct) for ip, ct in batch]
        )
        results.extend(batch_results)
        if i + _POLL_BATCH_SIZE < len(all_cams):
            await asyncio.sleep(_POLL_BATCH_DELAY)

    for ip, status, latency in results:
        state.camera_status_cache.setdefault(ip, {}).update({"status": status, "latency": latency})

    # Fetch #RER error for online Panasonic cameras.
    # Throttled to _ERROR_POLL_TTL per camera; at most _ERROR_POLL_BATCH per cycle
    # (oldest-due first) to spread requests across many status cycles.
    from app.cameras.panasonic import get_rer_error
    now_ts = _time.time()
    eligible = [
        (cam["url"], _error_poll_ts.get(cam["url"], 0))
        for cams in state.location_map.values()
        for cam in cams
        if cam.get("camera_type", "panasonic") == "panasonic"
        and state.camera_status_cache.get(cam["url"], {}).get("status") == "online"
        and now_ts - _error_poll_ts.get(cam["url"], 0) > _ERROR_POLL_TTL
    ]
    eligible.sort(key=lambda x: x[1])  # oldest first
    error_targets = [(ip,) for ip, _ in eligible[:_ERROR_POLL_BATCH]]
    if error_targets:
        error_results = await asyncio.gather(
            *[get_rer_error(ip) for (ip,) in error_targets],
            return_exceptions=True,
        )
        for (ip,), result in zip(error_targets, error_results):
            if isinstance(result, Exception) or result == (None, None):
                continue
            code, label = result
            _error_poll_ts[ip] = now_ts
            state.camera_error_cache[ip] = {"code": code, "label": label, "ts": now_ts}
            state.camera_status_cache.setdefault(ip, {}).update({"error_code": code, "error_label": label})

    # Poll BMD cameras for recording state + drive usage (for dashboard warning banner).
    from app.cameras.blackmagic import BlackmagicDriver as _BmdDriver
    _bmd_driver = _BmdDriver()
    bmd_eligible = [
        (cam["url"], _bmd_poll_ts.get(cam["url"], 0))
        for cams in state.location_map.values()
        for cam in cams
        if cam.get("camera_type") == "blackmagic"
        and state.camera_status_cache.get(cam["url"], {}).get("status") == "online"
        and now_ts - _bmd_poll_ts.get(cam["url"], 0) > _BMD_POLL_TTL
    ]
    bmd_eligible.sort(key=lambda x: x[1])
    bmd_targets = [ip for ip, _ in bmd_eligible[:_BMD_POLL_BATCH]]
    if bmd_targets:
        bmd_results = await asyncio.gather(
            *[_bmd_driver.get_recording_status(ip) for ip in bmd_targets],
            return_exceptions=True,
        )
        for ip, result in zip(bmd_targets, bmd_results):
            if isinstance(result, Exception):
                continue
            _bmd_poll_ts[ip] = now_ts
            state.camera_status_cache.setdefault(ip, {}).update({
                "bmd_recording": result.get("recording", False),
                "bmd_drive_used_pct": result.get("drive_used_pct"),
            })

    # Build full status payload
    status_data: dict = {}
    for loc, cams in state.location_map.items():
        for cam in cams:
            ip = cam["url"]
            cached = state.camera_status_cache.get(ip, {})
            status_data[ip] = {
                "ip": ip,
                "number": cam["number"],
                "location": loc,
                "status": cached.get("status", "offline"),
                "latency": cached.get("latency"),
                "camera_type": cam.get("camera_type", "panasonic"),
                "format": cam.get("format", ""),
                "model": cam.get("model", ""),
                "version": cam.get("version", ""),
                "error_code": cached.get("error_code"),
                "error_label": cached.get("error_label"),
                "bmd_recording": cached.get("bmd_recording"),
                "bmd_drive_used_pct": cached.get("bmd_drive_used_pct"),
                "tally_pgm": state.tally_state.get(ip, {}).get("pgm", False),
                "tally_pvw": state.tally_state.get(ip, {}).get("pvw", False),
            }

    # Detect transitions and handle side-effects (A, C)
    from app.services.alerts import fire as alert_fire
    from app.services.detection import auto_detect_and_update
    for ip, new_info in status_data.items():
        old_info = state.last_sent_status.get(ip)
        if old_info and new_info["status"] != old_info["status"]:
            event = "camera_offline" if new_info["status"] == "offline" else "camera_online"
            log_event(
                "CAMERA_STATUS_CHANGE",
                f"{ip} {old_info['status']} → {new_info['status']}",
            )
            # C: persist event
            latency = new_info.get("latency")
            _write_event(ip, new_info["status"], {"latency": latency})
            # A: fire webhook
            asyncio.create_task(
                alert_fire(event, ip, new_info, latency)
            )
            # Auto-detect camera type when it first comes online with no confirmed type
            if new_info["status"] == "online" and ip in state.pending_type_detection:
                asyncio.create_task(auto_detect_and_update(ip))
        elif not old_info:
            # First poll result — write initial state
            _write_event(ip, new_info["status"], {"latency": new_info.get("latency")})
            # Also trigger detection on first-seen online cameras
            if new_info["status"] == "online" and ip in state.pending_type_detection:
                asyncio.create_task(auto_detect_and_update(ip))

    # D: broadcast only changed entries to existing connections
    await broadcast_status(status_data, delta_only=True)
    state.last_sent_status = status_data

    return status_data


# ── Background loops ──────────────────────────────────────────────────────────

async def periodic_status_update() -> None:
    """Normal 10s polling loop for all cameras."""
    while True:
        await async_camera_status()
        await asyncio.sleep(CAMERA_POLL_INTERVAL)


async def fast_recovery_poll() -> None:
    """
    B — Adaptive polling: check offline cameras every 2s.
    Skips the TTL so recovery is detected in <2s instead of up to 10s.
    """
    while True:
        await asyncio.sleep(2)

        targets = [
            (cam["url"], cam.get("camera_type", "panasonic"))
            for cams in state.location_map.values()
            for cam in cams
            if state.failure_counts.get(cam["url"], 0) > 0
        ]
        if not targets:
            continue

        tasks = [_poll_camera(ip, ct, bypass_cache=True) for ip, ct in targets]
        results = await asyncio.gather(*tasks)

        for ip, status, latency in results:
            state.camera_status_cache.setdefault(ip, {}).update({"status": status, "latency": latency})

        # Detect recoveries and update broadcast
        changed: dict = {}
        from app.services.alerts import fire as alert_fire
        for ip, status, latency in results:
            old = state.last_sent_status.get(ip, {})
            if old.get("status") != status:
                cam_data = next(
                    (cam for cams in state.location_map.values() for cam in cams if cam["url"] == ip),
                    {},
                )
                entry = {
                    "ip": ip,
                    "number": cam_data.get("number", ""),
                    "location": cam_data.get("location", ""),
                    "status": status,
                    "latency": latency,
                    "camera_type": cam_data.get("camera_type", "panasonic"),
                    "format": cam_data.get("format", ""),
                    "model": cam_data.get("model", ""),
                    "version": cam_data.get("version", ""),
                }
                changed[ip] = entry
                state.last_sent_status[ip] = entry
                log_event("CAMERA_RECOVERY", f"{ip} → {status}")
                _write_event(ip, status, {"latency": latency})
                asyncio.create_task(
                    alert_fire(
                        "camera_online" if status == "online" else "camera_offline",
                        ip, entry, latency,
                    )
                )

        if changed:
            await broadcast_status(changed, delta_only=False)
