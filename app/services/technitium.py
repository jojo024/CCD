"""
Technitium DNS Server client.

Used for:
  - Fetching DHCP leases (Strategy 2 of camera discovery)
  - Writing/deleting A records after a camera is approved

API base: http://{host}/api/
Auth:      ?token=<api_token> query parameter on every request

Key endpoints:
  GET  /api/dhcp/leases/list        — all DHCP scopes and leases
  POST /api/zones/records/add       — create or overwrite an A record
  POST /api/zones/records/delete    — delete an A record
"""

import aiohttp

from app.log import logger


async def get_dhcp_leases(base_url: str, token: str) -> list[dict]:
    """
    Returns list of {"hostname", "address", "mac", "scope"}.
    Empty list on any error.
    """
    url = f"{base_url.rstrip('/')}/api/dhcp/leases/list"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                url, params={"token": token},
                timeout=aiohttp.ClientTimeout(total=5),
            ) as r:
                if r.status != 200:
                    logger.warning(f"Technitium DHCP leases: HTTP {r.status}")
                    return []
                data = await r.json(content_type=None)
                if data.get("status") != "ok":
                    logger.warning(f"Technitium DHCP leases: {data.get('errorMessage')}")
                    return []
                leases: list[dict] = []
                for scope in data.get("response", {}).get("leases", []):
                    scope_addr = scope.get("networkAddress", "")
                    for lease in scope.get("leases", []):
                        ip = lease.get("address", "")
                        if ip:
                            leases.append({
                                "hostname": lease.get("hostName", ""),
                                "address": ip,
                                "mac": lease.get("hardwareAddress", ""),
                                "scope": scope_addr,
                            })
                return leases
    except Exception as e:
        logger.warning(f"Technitium get_dhcp_leases: {e}")
        return []


async def add_a_record(base_url: str, token: str, zone: str, name: str, ip: str) -> bool:
    """
    Create or overwrite an A record: {name}.{zone} → ip.
    Returns True on success.
    """
    domain = f"{name}.{zone}" if not name.endswith(f".{zone}") else name
    url = f"{base_url.rstrip('/')}/api/zones/records/add"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                url,
                params={
                    "token": token,
                    "zone": zone,
                    "domain": domain,
                    "type": "A",
                    "ipAddress": ip,
                    "overwrite": "true",
                },
                timeout=aiohttp.ClientTimeout(total=5),
            ) as r:
                if r.status != 200:
                    logger.warning(f"Technitium add_a_record: HTTP {r.status}")
                    return False
                data = await r.json(content_type=None)
                ok = data.get("status") == "ok"
                if not ok:
                    logger.warning(f"Technitium add_a_record: {data.get('errorMessage')}")
                return ok
    except Exception as e:
        logger.warning(f"Technitium add_a_record: {e}")
        return False


async def test_connection(base_url: str, token: str) -> dict:
    """
    Verify connectivity and auth by hitting /api/settings/get.
    Returns {"ok": bool, "version": str|None, "error": str|None}.
    """
    url = f"{base_url.rstrip('/')}/api/settings/get"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                url, params={"token": token},
                timeout=aiohttp.ClientTimeout(total=5),
            ) as r:
                data = await r.json(content_type=None)
                if r.status == 200 and data.get("status") == "ok":
                    version = data.get("response", {}).get("dnsServerDomain")
                    return {"ok": True, "version": version, "error": None}
                return {"ok": False, "version": None, "error": data.get("errorMessage", f"HTTP {r.status}")}
    except Exception as e:
        return {"ok": False, "version": None, "error": str(e)}


async def sync_cameras_to_dns(base_url: str, token: str, zone: str, cameras: list[dict]) -> dict:
    """
    Upsert A records for cameras that have a non-IP name field.
    cameras: list of {"name": str, "ip": str}
    Returns {"synced": [...name], "skipped": [...name], "failed": [...name]}.
    """
    synced, skipped, failed = [], [], []
    for cam in cameras:
        name = (cam.get("name") or "").strip()
        ip   = (cam.get("ip")   or "").strip()
        if not name or not ip or name == ip:
            skipped.append(name or ip)
            continue
        ok = await add_a_record(base_url, token, zone, name, ip)
        (synced if ok else failed).append(name)
    return {"synced": synced, "skipped": skipped, "failed": failed}


async def delete_a_record(base_url: str, token: str, zone: str, name: str) -> bool:
    """Delete an A record for {name}.{zone}. Returns True on success."""
    domain = f"{name}.{zone}" if not name.endswith(f".{zone}") else name
    url = f"{base_url.rstrip('/')}/api/zones/records/delete"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                url,
                params={"token": token, "zone": zone, "domain": domain, "type": "A"},
                timeout=aiohttp.ClientTimeout(total=5),
            ) as r:
                if r.status != 200:
                    logger.warning(f"Technitium delete_a_record: HTTP {r.status}")
                    return False
                data = await r.json(content_type=None)
                ok = data.get("status") == "ok"
                if not ok:
                    logger.warning(f"Technitium delete_a_record: {data.get('errorMessage')}")
                return ok
    except Exception as e:
        logger.warning(f"Technitium delete_a_record: {e}")
        return False
