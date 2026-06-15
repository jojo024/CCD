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

import requests

from app.cameras.base import CameraDriver, CameraInfo
from app.log import log_error, log_event, logger


# ------------------------------------------------------------------ helpers

def _get_credentials(ip: str) -> tuple[str, str]:
    """Look up (username, password) for ip from the in-memory location_map."""
    import app.state as _state
    for cams in _state.location_map.values():
        for cam in cams:
            if cam.get("url") == ip:
                u, p = cam.get("username", ""), cam.get("password", "")
                if not u:
                    logger.debug(f"SonyDriver: no credentials configured for {ip}")
                return u, p
    logger.debug(f"SonyDriver: {ip} not found in location_map — no credentials")
    return "", ""


class PreemptiveDigestAuth(requests.auth.AuthBase):
    """
    Inject a Digest Authorization header on the first request without waiting
    for a 401 challenge.  Sony FR7 closes the TCP connection before issuing a
    401, so standard challenge-response never completes.  Sony accepts a
    simplified Digest form with static nonce/cnonce values.
    """
    def __init__(self, username, password):
        self.username = username
        self.password = password

    def _hash(self, x):
        return hashlib.md5(x.encode()).hexdigest()

    def __call__(self, r):
        # Static nonce/cnonce — Sony accepts these without a proper challenge
        # because it verifies the credential hash, not the nonce freshness.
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
    """
    Build a requests.Session pre-configured for Sony FR7.
    The Referer header is required — Sony rejects requests without it.
    The browser-like User-Agent prevents 403s on some firmware versions.
    """
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Referer": f"http://{ip}/",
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
    """
    Run a synchronous requests call in a thread with exponential-backoff retry.
    Retries on network exceptions and on HTTP status codes in retry_statuses.
    Non-retryable 4xx responses are returned immediately without retrying.
    """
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

            delay = base_delay * (2 ** attempt) * (1 + random.uniform(0, 0.3))
            logger.debug(
                f"_request_with_retry: attempt {attempt + 1}/{retries} failed ({type(e).__name__}: {e})"
                f" — retrying in {delay:.2f}s"
            )
            await asyncio.sleep(delay)

    raise last_exc


# ------------------------------------------------------------------ driver

class SonyDriver(CameraDriver):
    """
    Driver for Sony FR7 (and compatible) cameras.
    Uses the CGI HTTP API with preemptive Digest authentication.
    """

    # ------------------------------------------------ ping

    async def ping(self, ip: str) -> tuple[bool, int | None]:
        """
        Return (online, latency_ms).
        Always sends preemptive Digest auth — FR7 requires authentication on all endpoints.
        """
        user, pwd = _get_credentials(ip)
        session = _make_session(user, pwd, ip)
        try:
            start = time.perf_counter()
            r = await _request_with_retry(
                session.get,
                f"http://{ip}/command/inquiry.cgi?inq=system",
                timeout=1,
                retries=1,
            )
            latency = int((time.perf_counter() - start) * 1000)
            return r.status_code < 500, latency
        except Exception:
            return False, None
        finally:
            session.close()

    # ------------------------------------------------ send_command

    async def send_command(self, ip: str, command: str) -> dict:
        """
        Send a CGI command to the camera.
        command is a JSON string: {"path": "/command/...", "params": {...}}
        """
        try:
            cmd = json.loads(command)
        except Exception:
            logger.warning(f"SonyDriver.send_command({ip}): invalid command JSON: {command!r}")
            return {"error": f"Invalid Sony command format: {command!r}"}

        path = cmd.get("path", "")
        params = cmd.get("params", {})

        logger.debug(f"SonyDriver.send_command({ip}): {path} params={params}")

        user, pwd = _get_credentials(ip)
        session = _make_session(user, pwd, ip)

        try:
            r = await _request_with_retry(
                session.get,
                f"http://{ip}{path}",
                params=params,
                timeout=3,
            )

            result = {
                "status": "success" if r.status_code == 200 else "error",
                "code": r.status_code,
                "response": r.text.strip(),
            }
            logger.debug(f"SonyDriver.send_command({ip}): {path} → HTTP {r.status_code}")
            return result

        except Exception as e:
            logger.warning(f"SonyDriver.send_command({ip}): {path} request failed: {e}")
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
        """Sony FR7 does not expose a snapshot endpoint — always returns None."""
        return None

    # ------------------------------------------------ sync_time

    async def sync_time(self, ip: str, username: str = "", password: str = "") -> bool:
        """
        Push current system time to the camera via datetime.cgi.
        TimeZone is encoded as (UTC_offset_minutes / 30) + 24.
        Returns True on success (HTTP 200), False otherwise.
        """
        if not username:
            username, password = _get_credentials(ip)

        now = datetime.now().astimezone()
        offset_minutes = int(now.utcoffset().total_seconds() // 60)
        tz_code = (offset_minutes // 30) + 24
        weekday = (now.weekday() + 1) % 7 + 1
        time_str = now.strftime(f"%y%m%d%H%M%S{weekday}")

        session = _make_session(username, password, ip)

        try:
            r = await _request_with_retry(
                session.post,
                f"http://{ip}/command/datetime.cgi",
                data={"Time": time_str, "TimeZone": tz_code},
                timeout=3,
            )
            if r.status_code == 200:
                log_event("Sony sync_time", f"{ip}: time synced ({time_str}, tz_code={tz_code})")
                return True
            logger.warning(f"SonyDriver.sync_time({ip}): HTTP {r.status_code}")
            return False

        except Exception as e:
            logger.warning(f"SonyDriver.sync_time({ip}): {e}")
            return False

        finally:
            session.close()