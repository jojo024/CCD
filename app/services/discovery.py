"""
Camera discovery service.

Three strategies, layered so discovery works on both L2 and L3 networks:

  1. mDNS scan    — zeroconf _http._tcp on the local segment
  2. DHCP scan    — Technitium DHCP API to find devices across routed subnets
  3. IP range     — configurable CIDR ranges as universal L3 fallback

Found cameras go into an in-memory pending queue. Approved cameras are added
to inventory by the discovery route; dismissed ones are removed from the queue.
"""

import asyncio
import ipaddress
import time

import aiohttp

from app.log import logger
from app.services.technitium import get_dhcp_leases

# In-memory pending queue — survives only for the process lifetime
_pending: list[dict] = []
_pending_lock = asyncio.Lock()

# Ordered list of (path, driver) probes; first 200 OK wins
_PROBE_PATHS = [
    ("/control/api/v1/system", "blackmagic"),
    ("/command/inquiry.cgi?inq=system", "sony"),
    ("/cgi-bin/aw_ptz?cmd=%23O&res=1", "panasonic"),
]


async def _probe_ip(ip: str, hostname: str = "") -> dict | None:
    """
    Try each known camera HTTP path and return a candidate dict if any responds.
    Returns None if the host isn't a recognised camera.
    """
    try:
        async with aiohttp.ClientSession() as session:
            for path, driver in _PROBE_PATHS:
                try:
                    async with session.get(
                        f"http://{ip}{path}",
                        timeout=aiohttp.ClientTimeout(total=1.5),
                    ) as r:
                        if r.status == 200:
                            return {
                                "ip": ip,
                                "hostname": hostname,
                                "camera_type": driver,
                                "discovered_at": time.time(),
                            }
                except Exception:
                    continue
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Strategy 1: mDNS
# ---------------------------------------------------------------------------

async def scan_mdns(service_type: str = "_http._tcp.local.") -> list[dict]:
    """
    Browse mDNS for service_type for 5 seconds then probe found IPs.
    Requires: pip install zeroconf
    """
    try:
        from zeroconf import Zeroconf, ServiceBrowser
    except ImportError:
        logger.warning("discovery: zeroconf not installed — skipping mDNS scan")
        return []

    if not service_type.endswith("."):
        service_type += "."

    found: list[dict] = []

    class _Listener:
        def add_service(self, zc, stype, name):
            info = zc.get_service_info(stype, name)
            if info and info.addresses:
                ip = ".".join(str(b) for b in info.addresses[0])
                found.append({"ip": ip, "hostname": info.server or name})

        def remove_service(self, *_): pass
        def update_service(self, *_): pass

    zc = Zeroconf()
    ServiceBrowser(zc, service_type, _Listener())
    await asyncio.sleep(5)
    zc.close()

    tasks = [_probe_ip(f["ip"], f.get("hostname", "")) for f in found]
    results = await asyncio.gather(*tasks)
    return [r for r in results if r]


# ---------------------------------------------------------------------------
# Strategy 2: Technitium DHCP
# ---------------------------------------------------------------------------

async def scan_dhcp_leases(technitium_url: str, token: str) -> list[dict]:
    """Fetch DHCP leases from Technitium, then probe each IP."""
    leases = await get_dhcp_leases(technitium_url, token)
    tasks = [_probe_ip(l["address"], l.get("hostname", "")) for l in leases]
    results = await asyncio.gather(*tasks)
    return [r for r in results if r]


# ---------------------------------------------------------------------------
# Strategy 3: IP range
# ---------------------------------------------------------------------------

async def scan_ip_range(cidr: str) -> list[dict]:
    """Probe every host in a CIDR block concurrently."""
    try:
        net = ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        logger.warning(f"discovery: invalid CIDR {cidr!r}")
        return []
    tasks = [_probe_ip(str(ip)) for ip in net.hosts()]
    results = await asyncio.gather(*tasks)
    return [r for r in results if r]


# ---------------------------------------------------------------------------
# Full scan
# ---------------------------------------------------------------------------

async def run_full_scan(settings: dict) -> list[dict]:
    """
    Run all enabled strategies and merge new finds into the pending queue.

    settings keys expected:
      technitium_url, technitium_token
      mdns_enabled (bool), mdns_service_type (str)
      ip_ranges (list[str])

    Returns the list of newly-added candidates (not including ones already pending).
    """
    from sqlmodel import select
    from app.db import get_session
    from app.db_models import Camera

    with get_session() as session:
        existing_ips: set[str] = {c.ip for c in session.exec(select(Camera)).all()}

    candidates: list[dict] = []

    if settings.get("mdns_enabled", True):
        stype = settings.get("mdns_service_type", "_http._tcp.local.")
        candidates.extend(await scan_mdns(stype))

    turl = settings.get("technitium_url", "")
    ttoken = settings.get("technitium_token", "")
    if turl and ttoken:
        candidates.extend(await scan_dhcp_leases(turl, ttoken))

    for cidr in settings.get("ip_ranges", []):
        candidates.extend(await scan_ip_range(cidr))

    # Deduplicate and filter already-inventoried cameras
    seen: set[str] = set()
    new_candidates: list[dict] = []
    for c in candidates:
        ip = c["ip"]
        if ip in seen or ip in existing_ips:
            continue
        seen.add(ip)
        new_candidates.append(c)

    async with _pending_lock:
        pending_ips = {p["ip"] for p in _pending}
        added = [c for c in new_candidates if c["ip"] not in pending_ips]
        _pending.extend(added)

    return new_candidates


# ---------------------------------------------------------------------------
# Pending queue helpers
# ---------------------------------------------------------------------------

async def get_pending() -> list[dict]:
    async with _pending_lock:
        return list(_pending)


async def dismiss_pending(ip: str) -> bool:
    async with _pending_lock:
        before = len(_pending)
        _pending[:] = [p for p in _pending if p["ip"] != ip]
        return len(_pending) < before
