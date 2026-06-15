"""
Auto camera-type detection.

Detection order:
  1. Blackmagic — GET /control/api/v1/system/product → 200 + JSON productName
  2. Sony        — GET /command/inquiry.cgi?inq=system → 200 with ModelName= body,
                   or 401 with WWW-Authenticate: Digest realm="Sony".
                   FR7 locks down all endpoints, so if the unauthenticated probe
                   fails the detector falls back to an authenticated request using
                   whatever credentials are already stored in location_map.
  3. Panasonic   — fallback (most common; its own /cgi-bin/ paths are distinctive
                   in the reverse direction but we don't need them here)

model_hint written on detection uses the CAM_TYPE_TO_DRIVER shorthand keys so
CSV round-trips keep working: "BMD" → blackmagic, "FR7" → sony, "panasonic" → panasonic.
"""

import aiohttp

import app.state as state
from app.log import log_event, logger


async def detect_camera_type(ip: str) -> tuple[str, str]:
    """
    Probe ip and return (camera_type, model_hint).
    Always returns a result — falls back to ("panasonic", "panasonic") when
    neither BMD nor Sony endpoint responds with a recognisable fingerprint.
    """
    timeout = aiohttp.ClientTimeout(total=2)

    # ── Blackmagic ─────────────────────────────────────────────────────────────
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(
                f"http://{ip}/control/api/v1/system/product",
                timeout=timeout,
            ) as r:
                if r.status == 200:
                    data = await r.json(content_type=None)
                    model = data.get("productName", "Blackmagic")
                    log_event("AUTO_DETECT", f"{ip} → blackmagic ({model})")
                    return "blackmagic", "BMD"
                else:
                    logger.debug(f"AUTO_DETECT {ip}: BMD probe returned HTTP {r.status}")
    except Exception as exc:
        logger.debug(f"AUTO_DETECT {ip}: BMD probe failed ({type(exc).__name__}: {exc})")

    # ── Sony ───────────────────────────────────────────────────────────────────
    _sony_url = f"http://{ip}/command/inquiry.cgi?inq=system"
    _sony_keys = ("ModelName=", "SoftVersion=", "LanguageInfo=")

    # Pass 1: unauthenticated — works on cameras with open inquiry endpoints.
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(
                _sony_url,
                timeout=timeout,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                    "Referer": f"http://{ip}/",
                },
            ) as r:
                if r.status == 200:
                    text = await r.text()
                    if any(k in text for k in _sony_keys):
                        log_event("AUTO_DETECT", f"{ip} → sony (inquiry 200)")
                        return "sony", "FR7"
                    else:
                        logger.debug(f"AUTO_DETECT {ip}: Sony probe 200 but no known keys in body: {text[:80]!r}")
                elif r.status == 401:
                    auth_hdr = r.headers.get("WWW-Authenticate", "")
                    if "Sony" in auth_hdr:
                        log_event("AUTO_DETECT", f"{ip} → sony (401 realm)")
                        return "sony", "FR7"
                    else:
                        logger.debug(f"AUTO_DETECT {ip}: Sony probe 401 but realm not Sony: {auth_hdr!r}")
                else:
                    logger.debug(f"AUTO_DETECT {ip}: Sony probe returned HTTP {r.status}")
    except Exception as exc:
        logger.debug(f"AUTO_DETECT {ip}: Sony unauth probe failed ({type(exc).__name__}: {exc})")

    # Pass 2: authenticated — FR7 in locked-down mode closes the connection
    # before issuing a 401, so the unauthenticated probe gets a network error.
    # If we already have credentials stored for this IP, retry with Digest auth.
    import asyncio as _asyncio
    from app.cameras.sony import _get_credentials, _make_session
    _user, _pwd = _get_credentials(ip)
    if _user:
        _session = _make_session(_user, _pwd, ip)
        try:
            r = await _asyncio.to_thread(_session.get, _sony_url, timeout=2)
            if r.status_code == 200 and any(k in r.text for k in _sony_keys):
                log_event("AUTO_DETECT", f"{ip} → sony (auth inquiry 200)")
                return "sony", "FR7"
            logger.debug(f"AUTO_DETECT {ip}: Sony auth probe → HTTP {r.status_code}")
        except Exception as exc:
            logger.debug(f"AUTO_DETECT {ip}: Sony auth probe failed ({type(exc).__name__}: {exc})")
        finally:
            _session.close()

    # ── Panasonic (fallback) ───────────────────────────────────────────────────
    log_event("AUTO_DETECT", f"{ip} → panasonic (fallback)")
    return "panasonic", "panasonic"


async def auto_detect_and_update(ip: str) -> None:
    """
    Detect camera type for ip, write result to DB, reload location_map.
    Removes ip from state.pending_type_detection so we don't re-probe the same
    camera after a restart until load_from_db() re-evaluates the DB state.
    """
    from app.db import get_session
    from app.db_models import Camera
    from app.services.inventory import load_from_db
    from sqlmodel import select

    state.pending_type_detection.discard(ip)

    camera_type, model_hint = await detect_camera_type(ip)

    try:
        with get_session() as session:
            cam = session.exec(select(Camera).where(Camera.ip == ip)).first()
            if not cam:
                logger.warning(f"auto_detect_and_update({ip}): camera not found in DB — skipping write")
                return
            cam.camera_type = camera_type
            cam.model_hint = model_hint
            session.add(cam)
            session.commit()
        load_from_db()
        log_event("AUTO_DETECT", f"{ip}: DB updated — camera_type={camera_type!r} model_hint={model_hint!r}")
    except Exception as e:
        logger.warning(f"auto_detect_and_update({ip}): DB write failed: {e}")
