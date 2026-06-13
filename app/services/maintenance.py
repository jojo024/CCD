"""
Maintenance tasks — CameraEvent retention + scheduled camera actions.

Item 6  — nightly_event_prune(): deletes CameraEvents older than
           AppSetting "event_retention_days" (default 30).

Item 15 — run_scheduler(): checks AppSettings "schedule_home_hhmm" and
           "schedule_synctime_hhmm" every minute and fires the corresponding
           bulk action when the current HH:MM matches.
"""

import asyncio
import time
from datetime import datetime

from app.log import logger


# ── Item 6: Event retention ───────────────────────────────────────────────────

async def nightly_event_prune() -> None:
    """Delete CameraEvent rows older than event_retention_days. Runs once per day."""
    while True:
        await asyncio.sleep(86400)   # wait 24h before first prune (also runs on startup delay)
        _prune_once()


def _prune_once() -> None:
    from sqlmodel import select
    from app.db import get_session
    from app.db_models import AppSetting, CameraEvent
    from sqlalchemy import col

    with get_session() as session:
        row = session.get(AppSetting, "event_retention_days")
        days = int(row.value) if row and row.value.isdigit() else 30

    cutoff = time.time() - days * 86400

    try:
        from sqlmodel import delete as sql_delete
        with get_session() as session:
            result = session.exec(
                sql_delete(CameraEvent).where(col(CameraEvent.ts) < cutoff)
            )
            session.commit()
            count = result.rowcount
        if count:
            logger.info(f"maintenance: pruned {count} events older than {days} days")
    except Exception as e:
        logger.warning(f"maintenance: event prune failed: {e}")


# ── Item 15: Scheduled actions ────────────────────────────────────────────────

async def run_scheduler() -> None:
    """
    Check every minute whether a scheduled action should fire.

    AppSetting keys:
      schedule_home_hhmm      — e.g. "23:00" — home all active cameras
      schedule_synctime_hhmm  — e.g. "06:00" — sync time on all active cameras
    """
    _fired_this_minute: set[str] = set()

    while True:
        await asyncio.sleep(60)
        now_hhmm = datetime.now().strftime("%H:%M")

        # Clear fire-guard when minute rolls over
        if not _fired_this_minute or now_hhmm not in _fired_this_minute:
            _fired_this_minute.clear()

        from sqlmodel import select
        from app.db import get_session
        from app.db_models import AppSetting

        with get_session() as session:
            rows = {r.key: r.value for r in session.exec(select(AppSetting)).all()}

        home_time = rows.get("schedule_home_hhmm", "")
        sync_time = rows.get("schedule_synctime_hhmm", "")

        if home_time == now_hhmm and f"home:{now_hhmm}" not in _fired_this_minute:
            _fired_this_minute.add(f"home:{now_hhmm}")
            logger.info(f"scheduler: firing scheduled PTZ home at {now_hhmm}")
            asyncio.create_task(_home_all_cameras())

        if sync_time == now_hhmm and f"sync:{now_hhmm}" not in _fired_this_minute:
            _fired_this_minute.add(f"sync:{now_hhmm}")
            logger.info(f"scheduler: firing scheduled time sync at {now_hhmm}")
            asyncio.create_task(_sync_all_cameras(rows))


async def _home_all_cameras() -> None:
    """Send PTZ home command to all active online cameras."""
    from app.command_dispatcher import route_command
    import app.state as state

    tasks = [
        route_command({
            "ip": cam["url"],
            "controller": cam.get("camera_type", "panasonic"),
            "camera": cam.get("camera_type", "panasonic"),
            "command": {"type": "move", "action": "home"},
        })
        for cams in state.location_map.values()
        for cam in cams
        if state.camera_status_cache.get(cam["url"], {}).get("status") == "online"
        and not cam.get("maintenance")
    ]
    if tasks:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        ok = sum(1 for r in results if isinstance(r, dict) and r.get("status") == "success")
        logger.info(f"scheduler: home sent to {ok}/{len(tasks)} cameras")


async def _sync_all_cameras(rows: dict) -> None:
    """Run time sync on all active online cameras using scheduled credentials."""
    username = rows.get("schedule_sync_username", "")
    password = rows.get("schedule_sync_password", "")
    if not username or not password:
        logger.warning("scheduler: sync_time skipped — schedule_sync_username/password not set")
        return

    from app.cameras import get_driver
    import app.state as state

    async def _one(ip: str, camera_type: str) -> bool:
        try:
            return await get_driver(camera_type).sync_time(ip, username, password)
        except Exception:
            return False

    tasks = [
        _one(cam["url"], cam.get("camera_type", "panasonic"))
        for cams in state.location_map.values()
        for cam in cams
        if state.camera_status_cache.get(cam["url"], {}).get("status") == "online"
        and not cam.get("maintenance")
    ]
    if tasks:
        results = await asyncio.gather(*tasks)
        ok = sum(results)
        logger.info(f"scheduler: time sync OK {ok}/{len(tasks)} cameras")
