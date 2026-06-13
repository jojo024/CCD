"""
Alert service — fires webhook notifications on camera state changes.

Webhook URLs are stored in AppSetting key "alert_webhooks" as a
newline-separated list. Each URL receives a JSON POST on every
online→offline or offline→online transition.

Payload:
  {
    "event":           "camera_offline" | "camera_online",
    "ip":              "192.168.1.101",
    "number":          "42",
    "location":        "Studio A",
    "previous_status": "online",
    "latency_ms":      null,
    "timestamp":       "2026-06-14T09:31:00Z"
  }
"""

import asyncio
from datetime import datetime, timezone

import aiohttp

from app.log import logger


def _build_payload(event: str, ip: str, camera_data: dict, latency: int | None) -> dict:
    return {
        "event": event,
        "ip": ip,
        "number": camera_data.get("number", ""),
        "location": camera_data.get("location", ""),
        "previous_status": "online" if event == "camera_offline" else "offline",
        "latency_ms": latency,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


async def _post(url: str, payload: dict) -> None:
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                url, json=payload,
                timeout=aiohttp.ClientTimeout(total=5),
            ) as r:
                if r.status >= 400:
                    logger.warning(f"alerts: webhook {url} returned {r.status}")
    except Exception as e:
        logger.warning(f"alerts: webhook {url} failed: {e}")


async def fire(event: str, ip: str, camera_data: dict, latency: int | None = None) -> None:
    """
    Fire all configured webhooks. Called from async_camera_status on state transitions.
    Non-blocking — failures are logged but do not affect the polling loop.

    event: "camera_offline" | "camera_online"
    Suppressed when camera is in maintenance mode (Item 5).
    """
    # Item 5: skip alert for cameras in maintenance mode
    if camera_data.get("maintenance"):
        return

    from sqlmodel import select
    from app.db import get_session
    from app.db_models import AppSetting

    with get_session() as session:
        row = session.get(AppSetting, "alert_webhooks")
        raw = row.value if row else ""

    urls = [u.strip() for u in raw.splitlines() if u.strip()]
    if not urls:
        return

    payload = _build_payload(event, ip, camera_data, latency)
    await asyncio.gather(*[_post(url, payload) for url in urls], return_exceptions=True)
