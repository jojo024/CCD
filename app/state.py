import asyncio
from fastapi import WebSocket

# Camera inventory loaded from CSV
location_map: dict = {}

# Ping cache: ip -> (status_str, timestamp, latency_ms)
status_cache: dict = {}

# Live status: ip -> {"status": str, "latency": int|None, "error_code"?: str, "error_label"?: str}
camera_status_cache: dict = {}

# Latest Panasonic error status: ip -> {"code": str, "label": str, "ts": float}
camera_error_cache: dict = {}

# Model/version info: ip -> {"model", "title", "version", "format", "timestamp"}
camera_info_cache: dict = {}

# Consecutive failure counts per IP
failure_counts: dict = {}

# Last broadcast payload — used to avoid redundant WS sends
last_sent_status: dict = {}

# WebSocket client sets
status_clients: set[WebSocket] = set()
log_clients: set[WebSocket] = set()
connected_clients: set[WebSocket] = set()

# Locks
status_lock = asyncio.Lock()
location_lock = asyncio.Lock()

# IPs where camera_type has not been confirmed — eligible for auto-detection
# Populated by load_from_db(); entries removed when detection completes.
pending_type_detection: set[str] = set()

# ── Routing ───────────────────────────────────────────────────────────────────

# Current crosspoint state: (level, dest) -> source
crosspoint_map: dict[tuple[int, int], int] = {}

# Matrix source number -> camera IP  (loaded from AppSetting "router_source_map")
router_source_map: dict[int, str] = {}

# Per-protocol connection status: "swp08" | "emberplus" -> bool
routing_connected: dict[str, bool] = {"swp08": False, "emberplus": False}

# Tally state populated by TSL module: camera_ip (or "unmapped:N") -> tally entry
# Entry keys: pgm, pvw, tally3, tally4, label, address
tally_state: dict[str, dict] = {}

# TSL tally address -> camera IP (loaded from AppSetting "tally_address_map")
# v3.1 addresses are 0-254; v5.0 addresses are screen*1000+display
tally_address_map: dict[int, str] = {}
