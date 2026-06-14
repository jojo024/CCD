"""
Sony FR7 camera driver.

Protocol:  CGI over HTTP
Auth:      HTTP Digest (preemptive)
Time sync: POST /command/datetime.cgi
"""

import asyncio
import json
import time
import random
import hashlib
from datetime import datetime

import aiohttp
import requests

from app.cameras.base import CameraDriver, CameraInfo
from app.log import log_error, log_event, logger


# ------------------------------------------------------------------ helpers

def _get_credentials(ip: str) -> tuple[str, str]:
    import app.state as _state
    for cams in _state.location_map.values():
        for cam in cams:
            if cam.get("url") == ip:
                return cam.get("username", ""), cam.get("password", "")
    return "", ""


# ✅ Preemptive Digest generator
class PreemptiveDigestAuth(requests.auth.AuthBase):
    def __init__(self, username, password):
        self.username = username
        self.password = password

    def _hash(self, x):
        return hashlib.md5(x.encode()).hexdigest()

    def __call__(self, r):
        """
        Inject a basic preemptive Digest header.
        NOTE: Sony accepts simplified form without nonce challenge.
        """

        # These values are static/fake but Sony accepts them
        realm = "Sony"
        nonce = "0000000000000000"
        qop = "auth"
        nc = "00000001"
        cnonce = "abcdef123456"

        url = requests.utils.urlparse(r.url)
        uri = url.path
        if url.query:
            uri += f"?{url.query}"

        # A1
        ha1 = self._hash(f"{self.username}:{realm}:{self.password}")

        # A2
        ha2 = self._hash(f"{r.method}:{uri}")

        # response
        response = self._hash(f"{ha1}:{nonce}:{nc}:{cnonce}:{qop}:{ha2}")

        header = (
            f'Digest username="{self.username}", '
            f'realm="{realm}", '
            f'nonce="{nonce}", '
            f'uri="{uri}", '
            f'response="{response}", '
            f'qop={qop}, '
            f'nc={nc}, '
            f'cnonce="{cnonce}"'
        )

        r.headers["Authorization"] = header
        return r


def _make_session(user: str, pwd: str, ip: str) -> requests.Session:
    session = requests.Session()

    base_url = f"http://{ip}"

    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Referer": f"{base_url}/",  # ✅ CRITICAL FIX
    })

    if user:
        session.auth = PreemptiveDigestAuth(user, pwd)

    return session


# ------------------------------------------------------------------ retry

async def _request_with_retry(
    fn,
    *args,
    retries: int = 3,
    base_delay: float = 0.3,
    retry_statuses=(500, 502, 503, 504),
    **kwargs,
):
    last_exc = None

    for attempt in range(retries):
        try:
            resp = await asyncio.to_thread(fn, *args, **kwargs)

            if resp.status_code < 400:
                return resp

            if resp.status_code in retry_statuses:
                raise RuntimeError(f"Retryable HTTP {resp.status_code}")

            return resp

        except Exception as e:
            last_exc = e

            if attempt == retries - 1:
                raise

            delay = base_delay * (2 ** attempt)
            delay += random.uniform(0, delay * 0.3)

            await asyncio.sleep(delay)

    raise last_exc


# ------------------------------------------------------------------ driver

class SonyDriver(CameraDriver):

    # ------------------------------------------------ ping

    async def ping(self, ip: str) -> tuple[bool, int | None]:
        try:
            start = time.perf_counter()
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"http://{ip}/command/inquiry.cgi?inq=system",
                    timeout=aiohttp.ClientTimeout(total=1),
                ) as r:
                    latency = int((time.perf_counter() - start) * 1000)
                    return r.status < 500, latency
        except Exception:
            return False, None

    # ------------------------------------------------ send_command

    async def send_command(self, ip: str, command: str) -> dict:
        try:
            cmd = json.loads(command)
        except Exception:
            return {"error": f"Invalid Sony command format: {command!r}"}

        path = cmd.get("path", "")
        params = cmd.get("params", {})

        user, pwd = _get_credentials(ip)
        session = _make_session(user, pwd, ip)

        try:
            r = await _request_with_retry(
                session.get,
                f"http://{ip}{path}",
                params=params,
                timeout=3,
            )

            return {
                "status": "success" if r.status_code == 200 else "error",
                "code": r.status_code,
                "response": r.text.strip(),
            }

        except Exception as e:
            return {"error": "request failed", "details": str(e)}

        finally:
            session.close()

    # ------------------------------------------------ get_info

    async def get_info(self, ip: str) -> CameraInfo:

        model, title, version = "Sony FR7", "", ""

        user, pwd = _get_credentials(ip)
        session = _make_session(user, pwd, ip)
        has_auth = bool(user)

        def _parse(text: str) -> dict:
            result = {}
            for part in text.replace("&", "\n").splitlines():
                if "=" in part:
                    k, _, v = part.partition("=")
                    result[k.strip()] = v.strip()
            return result

        try:
            for endpoint, keys in [
                ("/command/inquiry.cgi?inq=system",  ["ModelName", "SoftVersion"]),
                ("/command/inquiry.cgi?inq=network", ["CameraName"]),
            ]:
                try:
                    r = await _request_with_retry(
                        session.get,
                        f"http://{ip}{endpoint}",
                        timeout=2,
                    )

                    log_event(
                        "Sony get_info",
                        f"{ip} {endpoint}: HTTP {r.status_code} "
                        f"auth={'digest' if has_auth else 'none'} "
                        f"body={r.text[:120]!r}",
                    )

                    if r.status_code == 200:
                        parsed = _parse(r.text)

                        if "ModelName" in keys:
                            model = (
                                parsed.get("ModelName")
                                or parsed.get("Model")
                                or parsed.get("ProductName")
                                or model
                            )

                        if "SoftVersion" in keys:
                            version = (
                                parsed.get("SoftVersion")
                                or parsed.get("FirmwareVersion")
                                or parsed.get("Version")
                                or version
                            )

                        if "CameraName" in keys:
                            title = (
                                parsed.get("CameraName")
                                or parsed.get("DeviceName")
                                or title
                            )

                except Exception as exc:
                    log_error("Sony get_info", f"{ip} {endpoint}: {exc}")

        except Exception as e:
            log_error("Sony get_info", f"{ip}: {e}")

        finally:
            session.close()

        return CameraInfo(model=model, title=title, version=version)

    # ------------------------------------------------ snapshot

    async def get_snapshot(self, ip: str) -> bytes | None:
        return None

    # ------------------------------------------------ sync_time

    async def sync_time(self, ip: str, username: str = "", password: str = "") -> bool:

        if not username:
            username, password = _get_credentials(ip)

        now = datetime.now().astimezone()
        offset_minutes = int(now.utcoffset().total_seconds() // 60)
        tz_code = (offset_minutes // 30) + 24
        weekday = (now.weekday() + 1) % 7 + 1
        time_str = now.strftime(f"%y%m%d%H%M%S{weekday}")

        session = _make_session(username, password)

        try:
            r = await _request_with_retry(
                session.post,
                f"http://{ip}/command/datetime.cgi",
                data={"Time": time_str, "TimeZone": tz_code},
                timeout=3,
            )
            return r.status_code == 200

        except Exception as e:
            logger.warning(f"SonyDriver.sync_time({ip}): {e}")
            return False

        finally:
            session.close()