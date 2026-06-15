"""
System management routes.

Fixes applied (v1.2.0):
  Item 1 — All requests.get() calls wrapped in asyncio.to_thread() so they
            no longer block the async event loop.
  Item 2 — sync_time now dispatches all cameras concurrently with asyncio.gather().
"""

import asyncio
import os

import requests
from requests.auth import HTTPDigestAuth
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

import app.state as state
from app.cameras import get_driver
from app.config import LOG_FILE, STATIC_DIR, format_hex_map, freq_domain_map
from app.log import log_event, log_error
from app.routes.auth import require_admin, require_page
from app.services.status import update_models, async_camera_status

router = APIRouter()

# ── Page serving ──────────────────────────────────────────────────────────────

@router.get("/heatmap", dependencies=[Depends(require_page("heatmap"))])
async def serve_heatmap():
    return FileResponse(os.path.join(STATIC_DIR, "heatmap.html"))

@router.get("/snapshots", dependencies=[Depends(require_page("snapshots"))])
async def serve_snapshots():
    return FileResponse(os.path.join(STATIC_DIR, "snapshots.html"))

@router.get("/monitoring", dependencies=[Depends(require_page("monitoring"))])
async def serve_monitoring():
    return FileResponse(os.path.join(STATIC_DIR, "monitoring.html"))

@router.get("/camera_settings", dependencies=[Depends(require_page("camera_settings"))])
async def serve_camera_settings():
    return FileResponse(os.path.join(STATIC_DIR, "settings.html"))

@router.get("/scene_settings", dependencies=[Depends(require_page("scene_settings"))])
async def serve_scene_settings():
    return FileResponse(os.path.join(STATIC_DIR, "scene_settings.html"))

@router.get("/discovery", dependencies=[Depends(require_page("discovery"))])
async def serve_discovery():
    return FileResponse(os.path.join(STATIC_DIR, "discovery.html"))

@router.get("/routing", dependencies=[Depends(require_page("routing"))])
async def serve_routing():
    return FileResponse(os.path.join(STATIC_DIR, "routing.html"))

@router.get("/bmd", dependencies=[Depends(require_page("bmd"))])
async def serve_bmd():
    return FileResponse(os.path.join(STATIC_DIR, "bmd.html"))


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get(url: str, auth: HTTPDigestAuth, timeout: int = 5):
    """Non-blocking wrapper for requests.get (Item 1)."""
    return await asyncio.to_thread(requests.get, url, auth=auth, timeout=timeout)


# ── Time sync (Item 2: concurrent gather) ────────────────────────────────────

@router.post("/sync_time")
async def sync_time(data: dict):
    username = data.get("username")
    password = data.get("password")

    if not username or not password:
        raise HTTPException(status_code=400, detail="Missing username or password")

    await async_camera_status()

    online_cams = [
        (cam["url"], cam.get("camera_type", "panasonic"))
        for cams in state.location_map.values()
        for cam in cams
        if state.camera_status_cache.get(cam["url"], {}).get("status") == "online"
    ]

    async def _sync_one(ip: str, camera_type: str) -> tuple[str, str, bool]:
        try:
            driver = get_driver(camera_type)
            ok = await driver.sync_time(ip, username, password)
        except Exception as e:
            log_error("TIME_SYNC_ERROR", f"{ip} - {e}")
            ok = False
        return ip, camera_type, ok

    results = await asyncio.gather(*[_sync_one(ip, ct) for ip, ct in online_cams])

    synced, failures = [], []
    for ip, camera_type, ok in results:
        if ok:
            log_event("TIME_SYNC", f"{ip} ({camera_type}) time synced")
            synced.append(ip)
        else:
            log_error("TIME_SYNC_FAIL", f"{ip} ({camera_type}) failed")
            failures.append(ip)

    result: dict = {"status": "success" if not failures else "partial", "synced": synced}
    if failures:
        result["failed"] = failures
        return JSONResponse(content=result, status_code=207)
    return result


# ── Frequency switch (Item 1: to_thread) ─────────────────────────────────────

@router.post("/update_camera_frequency", dependencies=[Depends(require_admin)])
async def update_camera_frequency(data: dict):
    format_name = data.get("format")
    username = data.get("username")
    password = data.get("password")

    hex_val = format_hex_map.get(format_name)
    if not hex_val:
        raise HTTPException(status_code=400, detail="Invalid format name")

    target_domain = freq_domain_map.get(hex_val.upper(), "")
    auth = HTTPDigestAuth(username, password)

    targets = [
        cam["url"]
        for cams in state.location_map.values()
        for cam in cams
        if state.camera_status_cache.get(cam["url"], {}).get("status") == "online"
        and freq_domain_map.get(
            cam.get("format", "").replace("0x", "").upper().zfill(2), ""
        ) != target_domain
    ]

    async def _switch(ip: str) -> str | None:
        try:
            r = await _get(
                f"http://{ip}/cgi-bin/aw_cam?cmd=OSE:77:{target_domain}&res=1",
                auth, timeout=5,
            )
            if r.status_code == 200:
                log_event("FREQ_SWITCH", f"{ip} -> domain {target_domain}")
                return ip
            log_error("FREQ_SWITCH_FAIL", f"{ip} status {r.status_code}")
        except Exception as e:
            log_error("FREQ_SWITCH_FAIL", f"{ip} -> {e}")
        return None

    results = await asyncio.gather(*[_switch(ip) for ip in targets])
    rebooting = [ip for ip in results if ip]
    return {"rebooting": rebooting}


# ── Format apply (Item 1: to_thread on every requests call) ──────────────────

@router.post("/apply_camera_format", dependencies=[Depends(require_admin)])
async def apply_camera_format(data: dict):
    format_name = data.get("format")
    username = data.get("username")
    password = data.get("password")

    if not format_name or format_name not in format_hex_map:
        raise HTTPException(status_code=400, detail="Invalid format")

    hex_value = format_hex_map[format_name].upper()
    required_domain = freq_domain_map.get(hex_value)
    updated, already_correct, failed = [], [], []
    seen_ips: set = set()
    auth = HTTPDigestAuth(username, password)

    for cams in state.location_map.values():
        for cam in cams:
            ip = cam["url"]
            number = cam.get("number")
            if ip in seen_ips:
                continue
            seen_ips.add(ip)

            if state.camera_status_cache.get(ip, {}).get("status") != "online":
                continue

            try:
                r = await _get(f"http://{ip}/cgi-bin/aw_cam?cmd=QSA:87&res=1", auth)
                if r.status_code != 200:
                    failed.append(f"{number} ({ip}) - format query failed")
                    continue

                current_hex = ""
                for line in r.text.strip().splitlines():
                    if "OSA:87:" in line:
                        current_hex = line.split("OSA:87:")[-1].strip().upper().zfill(2)
                        break

                current_domain = freq_domain_map.get(current_hex)
                if current_domain != required_domain:
                    r = await _get(
                        f"http://{ip}/cgi-bin/aw_cam?cmd=OSE:77:{required_domain}&res=1",
                        auth, timeout=10,
                    )
                    if r.status_code != 200:
                        failed.append(f"{number} ({ip}) - freq switch failed")
                        continue
                    await asyncio.sleep(20)

                if current_hex != hex_value:
                    r = await _get(
                        f"http://{ip}/cgi-bin/aw_cam?cmd=OSA:87:{hex_value}&res=1",
                        auth, timeout=10,
                    )
                    if r.status_code != 200:
                        failed.append(f"{number} ({ip}) - format set failed")
                        continue
                    await asyncio.sleep(1)

                r = await _get(f"http://{ip}/cgi-bin/aw_cam?cmd=QSA:87&res=1", auth)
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
                failed.append(f"{number} ({ip}) - exception: {e}")

    state.camera_info_cache.clear()
    await update_models()
    await async_camera_status()
    return {"updated": updated, "already_correct": already_correct, "failed": failed}


# ── Log management ────────────────────────────────────────────────────────────

@router.get("/view_log", response_class=HTMLResponse)
def view_log():
    try:
        with open(LOG_FILE, "r") as f:
            content = f.read()
        return f"<pre style='white-space:pre-wrap;word-wrap:break-word;padding:1em;background:#111;color:#eee'>{content}</pre>"
    except FileNotFoundError:
        return "<p>Log file not found.</p>"


@router.get("/download_log")
async def download_log():
    return FileResponse(LOG_FILE, media_type="text/plain", filename="system.log")


@router.post("/clear_log", dependencies=[Depends(require_admin)])
async def clear_log():
    open(LOG_FILE, "w").close()
    log_event("CLEAR_LOG", "Log cleared")
    return {"status": "Log cleared"}


# ── Sony auth diagnostic ──────────────────────────────────────────────────────

@router.get("/api/debug/sony-probe")
async def sony_probe(ip: str):
    """
    Probe a Sony camera with three auth strategies and return the raw
    request/response details so auth failures can be diagnosed.

    Tests:
      1. No auth (just Referer) — reveals what the camera returns when
         unauthenticated, including the WWW-Authenticate challenge header.
      2. HTTPDigestAuth — challenge-response; r.history shows the 401 leg.
      3. PreemptiveDigestAuth — static realm="Sony"; shows the exact
         Authorization header we compute so the hash can be verified.
    """
    import requests as _req
    import requests.auth as _reqauth
    from app.cameras.sony import _get_credentials, _make_preemptive_session

    user, pwd = _get_credentials(ip)
    url = f"http://{ip}/command/inquiry.cgi?inq=system"
    _hdrs = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Referer": f"http://{ip}/"}
    results: dict = {"ip": ip, "url": url, "username": user, "credentials_found": bool(user)}

    # ── Test 1: no auth ────────────────────────────────────────────────────────
    try:
        r = await asyncio.to_thread(_req.get, url, headers=_hdrs, timeout=3)
        results["test_no_auth"] = {
            "status": r.status_code,
            "www_authenticate": r.headers.get("WWW-Authenticate"),
            "body": r.text[:500],
        }
    except Exception as e:
        results["test_no_auth"] = {"error": type(e).__name__ + ": " + str(e)}

    # ── Test 2: standard HTTPDigestAuth ───────────────────────────────────────
    if user:
        session2 = _req.Session()
        session2.headers.update(_hdrs)
        session2.auth = _reqauth.HTTPDigestAuth(user, pwd)
        try:
            r2 = await asyncio.to_thread(session2.get, url, timeout=3)
            results["test_http_digest"] = {
                "status": r2.status_code,
                "authorization_sent": r2.request.headers.get("Authorization"),
                "challenge_received": [
                    {"status": hr.status_code,
                     "www_authenticate": hr.headers.get("WWW-Authenticate")}
                    for hr in r2.history
                ],
                "body": r2.text[:500],
            }
        except Exception as e:
            results["test_http_digest"] = {"error": type(e).__name__ + ": " + str(e)}
        finally:
            session2.close()

    # ── Test 3: preemptive Digest (realm="Sony", static nonce) ────────────────
    if user:
        pre = _make_preemptive_session(user, pwd, ip)
        try:
            # Prepare once to capture the Authorization header we compute
            prep = pre.prepare_request(_req.Request("GET", url))
            r3 = await asyncio.to_thread(pre.get, url, timeout=3)
            results["test_preemptive"] = {
                "status": r3.status_code,
                "authorization_sent": prep.headers.get("Authorization"),
                "body": r3.text[:500],
            }
        except Exception as e:
            results["test_preemptive"] = {"error": type(e).__name__ + ": " + str(e)}
        finally:
            pre.close()

    return results
