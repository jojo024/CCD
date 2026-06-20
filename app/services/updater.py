"""
Self-update service for CCD.

Flow
----
1. start_background_checker() runs on startup — checks GitHub Releases once,
   then repeats every CHECK_INTERVAL_HOURS.
2. check() fetches /releases/latest from the GitHub API and caches the result.
3. apply() downloads the platform binary, verifies its SHA-256 checksum against
   checksums.txt, writes the new binary to disk, then schedules an asyncio task
   that (after a 1.5 s flush window) replaces the running binary and relaunches
   the process.

Only functional when running as a PyInstaller --onefile bundle (sys.frozen)
with a tagged release version. In dev mode all operations are no-ops / errors.

Platform notes
--------------
Linux  — the running binary can be renamed while in use (Linux keeps the inode
         open). We rename exe → exe.bak, rename tmp → exe, then spawn a fresh
         process and exit.
Windows — the running .exe is locked; we cannot rename it.  We write the new
          binary as <exe>.new, drop a self-deleting .bat alongside it that
          (after a short wait) moves the .new over the .exe and restarts the app,
          then we exit the current process.
"""

import asyncio
import hashlib
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from typing import Optional

import aiohttp

from app.log import logger
from app.version import VERSION, can_self_update, is_release

GITHUB_REPO = "jojo024/CCD"
CHECK_INTERVAL_HOURS = 24

_TIMEOUT_API = aiohttp.ClientTimeout(total=30)
_TIMEOUT_DL = aiohttp.ClientTimeout(total=300)  # 5 min for binary download


# ── Status ────────────────────────────────────────────────────────────────────

class _Status:
    current_version: str = VERSION
    latest_version: str = ""
    update_available: bool = False
    release_url: str = ""
    release_notes: str = ""
    checked_at: Optional[str] = None
    error: str = ""
    self_update_supported: bool = can_self_update()

    def as_dict(self) -> dict:
        return {
            "current_version": self.current_version,
            "latest_version": self.latest_version,
            "update_available": self.update_available,
            "release_url": self.release_url,
            "release_notes": self.release_notes,
            "checked_at": self.checked_at,
            "error": self.error,
            "self_update_supported": self.self_update_supported,
        }


_cached = _Status()
_lock = asyncio.Lock()


def get_status() -> dict:
    return _cached.as_dict()


# ── Background checker ────────────────────────────────────────────────────────

async def start_background_checker() -> None:
    """Runs an initial check then re-checks on CHECK_INTERVAL_HOURS cadence."""
    await asyncio.sleep(90)  # let the app finish startup before hitting GitHub
    while True:
        await check()
        await asyncio.sleep(CHECK_INTERVAL_HOURS * 3600)


# ── Check ─────────────────────────────────────────────────────────────────────

async def check() -> dict:
    global _cached
    async with _lock:
        s = _Status()
        s.checked_at = datetime.now(timezone.utc).isoformat()
        try:
            rel = await _fetch_latest_release()
            s.latest_version = rel.get("tag_name", "")
            s.release_url = rel.get("html_url", "")
            s.release_notes = rel.get("body", "")
            if is_release() and s.latest_version:
                s.update_available = _is_newer(s.latest_version, VERSION)
        except Exception as exc:
            s.error = str(exc)
            logger.warning(f"update: check failed: {exc}")
        _cached = s
    return _cached.as_dict()


async def _fetch_latest_release() -> dict:
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    async with aiohttp.ClientSession(timeout=_TIMEOUT_API) as session:
        async with session.get(url, headers={"Accept": "application/vnd.github+json"}) as resp:
            if resp.status != 200:
                raise RuntimeError(f"GitHub API returned HTTP {resp.status}")
            return await resp.json()


# ── Apply ─────────────────────────────────────────────────────────────────────

async def apply() -> None:
    """
    Downloads, verifies, and writes the new binary to disk, then schedules the
    binary swap + process relaunch 1.5 s after this coroutine returns (allowing
    the HTTP response to flush first).

    Raises RuntimeError on any failure before the binary is on disk.
    """
    if not can_self_update():
        raise RuntimeError("Self-update is only available in a packaged release build")

    exe_path = sys.executable
    exe_dir = os.path.dirname(os.path.abspath(exe_path))

    rel = await _fetch_latest_release()
    tag = rel.get("tag_name", "")
    if not _is_newer(tag, VERSION):
        raise RuntimeError(f"Already up to date ({VERSION})")

    want = _asset_name()
    bin_url = sum_url = ""
    for asset in rel.get("assets", []):
        if asset["name"] == want:
            bin_url = asset["browser_download_url"]
        elif asset["name"] == "checksums.txt":
            sum_url = asset["browser_download_url"]

    if not bin_url:
        raise RuntimeError(f'No release asset "{want}" found for this platform')

    logger.info(f"update: downloading {want} ({tag})")
    binary = await _download(bin_url)
    logger.info(f"update: downloaded {len(binary):,} bytes")

    if sum_url:
        sums_raw = await _download(sum_url)
        expected = _checksum_for(sums_raw.decode("utf-8", errors="replace"), want)
        if expected:
            got = hashlib.sha256(binary).hexdigest()
            if got.lower() != expected.lower():
                raise RuntimeError(f"SHA-256 mismatch for {want} — update aborted")
            logger.info(f"update: checksum verified for {want}")

    # Write new binary alongside current exe (platform-specific path).
    if sys.platform == "win32":
        new_path = exe_path + ".new"
        with open(new_path, "wb") as f:
            f.write(binary)
    else:
        old_mode = os.stat(exe_path).st_mode
        fd, new_path = tempfile.mkstemp(dir=exe_dir, prefix=".ccd-update-")
        with os.fdopen(fd, "wb") as f:
            f.write(binary)
        os.chmod(new_path, old_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    logger.info(f"update: new binary staged at {new_path}, scheduling restart")
    asyncio.create_task(_deferred_relaunch(exe_path, new_path))


async def _deferred_relaunch(exe_path: str, new_path: str) -> None:
    """Sleeps briefly so the HTTP response can flush, then triggers the swap."""
    await asyncio.sleep(1.5)
    if sys.platform == "win32":
        _replace_windows(exe_path, new_path)
    else:
        _replace_unix(exe_path, new_path)


async def _download(url: str) -> bytes:
    async with aiohttp.ClientSession(timeout=_TIMEOUT_DL) as session:
        async with session.get(url) as resp:
            if resp.status != 200:
                raise RuntimeError(f"Download returned HTTP {resp.status}")
            return await resp.read()


# ── Platform-specific replace + relaunch ─────────────────────────────────────

def _replace_unix(exe_path: str, new_path: str) -> None:
    """
    Atomic replace on Linux/macOS: rename exe → exe.bak, new → exe, then
    spawn a fresh instance and exit.  The running process keeps its inode open
    and finishes cleanly; the new binary takes over the original path.
    """
    bak = exe_path + ".bak"
    try:
        os.rename(exe_path, bak)
        os.rename(new_path, exe_path)
    except Exception as exc:
        logger.error(f"update: rename failed: {exc}")
        try:
            os.rename(bak, exe_path)  # rollback
        except OSError:
            pass
        try:
            os.unlink(new_path)
        except OSError:
            pass
        return

    logger.info("update: binary swapped — relaunching")
    time.sleep(0.3)
    subprocess.Popen([exe_path] + sys.argv[1:], close_fds=True)
    os._exit(0)


def _replace_windows(exe_path: str, new_path: str) -> None:
    """
    On Windows the running .exe is locked.  We drop a self-deleting .bat
    in the same directory that (after a 3 s grace period) moves new_path over
    exe_path and relaunches, then we exit the current process.
    """
    exe_dir = os.path.dirname(os.path.abspath(exe_path))
    bat_content = (
        "@echo off\n"
        "ping 127.0.0.1 -n 4 > nul\n"              # ~3 s wait
        f'move /Y "{new_path}" "{exe_path}"\n'
        f'start "" "{exe_path}"\n'
        'del "%~f0"\n'
    )
    fd, bat_path = tempfile.mkstemp(suffix=".bat", dir=exe_dir)
    with os.fdopen(fd, "w") as f:
        f.write(bat_content)

    subprocess.Popen(
        ["cmd.exe", "/c", bat_path],
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )
    logger.info("update: swap script launched — exiting for restart")
    time.sleep(0.5)
    os._exit(0)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _asset_name() -> str:
    """Release asset filename for this platform (must match the CI matrix naming)."""
    goos = "windows" if sys.platform == "win32" else "linux"
    name = f"ccd-{goos}-amd64"
    if sys.platform == "win32":
        name += ".exe"
    return name


def _is_newer(a: str, b: str) -> bool:
    pa, pb = _parse_semver(a), _parse_semver(b)
    return pa is not None and pb is not None and pa > pb


def _parse_semver(s: str) -> Optional[tuple]:
    s = re.sub(r"[-+].*", "", s.strip().lstrip("v"))
    parts = s.split(".")
    if len(parts) != 3:
        return None
    try:
        return tuple(int(p) for p in parts)
    except ValueError:
        return None


def _checksum_for(contents: str, filename: str) -> str:
    """Parse a sha256sum-style file and return the hex digest for filename."""
    for line in contents.splitlines():
        parts = line.split()
        if len(parts) == 2:
            digest, name = parts
            if name.lstrip("*") == filename:
                return digest
    return ""
