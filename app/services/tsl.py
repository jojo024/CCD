"""
TSL UMD (Under Monitor Display) tally receiver.

Listens on UDP for TSL v3.1 and v5.0 tally messages from production
switchers, multiviewers, and router controllers. Updates state.tally_state
per camera IP using the address→IP map in state.tally_address_map.

──────────────────────────────────────────────
TSL v3.1 packet format (18 bytes, UDP):
──────────────────────────────────────────────
  Byte 0   : Address (0–254)
  Byte 1   : Control
               bit 0  = Tally 1  (Red   by default; check your device docs)
               bit 1  = Tally 2  (Green by default)
               bit 2  = Tally 3
               bit 3  = Tally 4
               bits 4–6 = Brightness (0=off … 7=full; ignored here)
               bit 7  = reserved
  Bytes 2–17: Label — 16 ASCII chars, null-padded

Ross Video convention (common): Tally 1 = Preview, Tally 2 = Program.
The `pgm_bit` / `pvw_bit` settings in AppSetting let you swap this if needed.

──────────────────────────────────────────────
TSL v5.0 packet format (variable, UDP):
──────────────────────────────────────────────
  Header (6 bytes):
    Bytes 0–1: Screen index  (uint16 LE)
    Bytes 2–5: Length of following display data (uint32 LE)

  Each display entry (52 bytes):
    Bytes 0–1: Display index (uint16 LE)
    Byte  2  : Control 1
                 bits 0–1 = Tally 1 color (00=off 01=red 10=green 11=amber)
                 bits 2–3 = Tally 2 color
                 bits 4–5 = Tally 3 color
                 bits 6–7 = Tally 4 color
    Byte  3  : Control 2 / brightness (ignored)
    Bytes 4–19 : Left text  (16 chars)
    Bytes 20–35: Right text (16 chars)
    Bytes 36–51: UMD text   (16 chars)

For v5.0 the address used is Screen*1000 + Display (so screen 1, display 3 = address 1003).
Configure tally_address_map accordingly.
"""

import asyncio
import struct

import app.state as state
from app.log import logger

DEFAULT_PORT = 8900

# v3.1 sizes
_V31_MIN = 2      # minimum: address + control (label optional)
_V31_LABEL_LEN = 16

# v5.0 sizes
_V50_HEADER = 6   # screen (2) + data_length (4)
_V50_DISPLAY = 52  # index (2) + ctrl1 (1) + ctrl2 (1) + left (16) + right (16) + text (16)

# Color encoding for v5.0 ctrl1 (2 bits per tally)
_V50_COLOR_OFF   = 0b00
_V50_COLOR_RED   = 0b01
_V50_COLOR_GREEN = 0b10
_V50_COLOR_AMBER = 0b11


def _color_name(bits: int) -> str:
    return {0: "off", 1: "red", 2: "green", 3: "amber"}.get(bits & 0x3, "off")


def _parse_v31(data: bytes, pgm_bit: int = 1, pvw_bit: int = 0) -> None:
    """
    Parse one TSL v3.1 datagram and update state.tally_state.

    pgm_bit: which tally bit (0-3) means "program" at your facility (default 1)
    pvw_bit: which tally bit (0-3) means "preview" (default 0)
    """
    if len(data) < _V31_MIN:
        return

    address = data[0]
    ctrl    = data[1]
    label   = data[2: 2 + _V31_LABEL_LEN].decode("ascii", errors="replace").rstrip("\x00 ") if len(data) > 2 else ""

    bits    = ctrl & 0x0F           # lower 4 bits are tally 1-4
    pgm     = bool(bits & (1 << pgm_bit))
    pvw     = bool(bits & (1 << pvw_bit))
    tally3  = bool(bits & 0x04)
    tally4  = bool(bits & 0x08)

    _apply(address, pgm, pvw, tally3, tally4, label, "v3.1")


def _parse_v50(data: bytes) -> None:
    """Parse one TSL v5.0 datagram (may contain multiple display entries)."""
    if len(data) < _V50_HEADER:
        return

    screen      = struct.unpack_from("<H", data, 0)[0]
    data_length = struct.unpack_from("<I", data, 2)[0]
    payload     = data[_V50_HEADER: _V50_HEADER + data_length]

    offset = 0
    while offset + _V50_DISPLAY <= len(payload):
        display = struct.unpack_from("<H", payload, offset)[0]
        ctrl1   = payload[offset + 2]

        t1_color = (ctrl1 >> 0) & 0x3
        t2_color = (ctrl1 >> 2) & 0x3
        t3_color = (ctrl1 >> 4) & 0x3
        t4_color = (ctrl1 >> 6) & 0x3

        label_bytes = payload[offset + 36: offset + 52]   # UMD / text field
        label = label_bytes.decode("ascii", errors="replace").rstrip("\x00 ")

        # Program = any tally that is red or amber; Preview = green or amber
        pgm    = t1_color in (_V50_COLOR_RED, _V50_COLOR_AMBER) or \
                 t2_color in (_V50_COLOR_RED, _V50_COLOR_AMBER)
        pvw    = t1_color in (_V50_COLOR_GREEN, _V50_COLOR_AMBER) or \
                 t2_color in (_V50_COLOR_GREEN, _V50_COLOR_AMBER)
        tally3 = t3_color != _V50_COLOR_OFF
        tally4 = t4_color != _V50_COLOR_OFF

        # Composite address: screen * 1000 + display (configure map accordingly)
        address = screen * 1000 + display
        _apply(address, pgm, pvw, tally3, tally4, label, "v5.0")

        offset += _V50_DISPLAY


def _write_tally_event(ip: str, event_type: str, label: str) -> None:
    """Persist a tally state change to CameraEvent."""
    import json as _json
    from app.db import get_session
    from app.db_models import CameraEvent
    import time as _time
    try:
        with get_session() as session:
            session.add(CameraEvent(ip=ip, event_type=event_type, ts=_time.time(),
                                    extra=_json.dumps({"label": label})))
            session.commit()
    except Exception as e:
        logger.warning(f"tsl: failed to write event {event_type} for {ip}: {e}")


def _apply(address: int, pgm: bool, pvw: bool,
           tally3: bool, tally4: bool, label: str, version: str) -> None:
    cam_ip = state.tally_address_map.get(address)
    entry  = {"pgm": pgm, "pvw": pvw, "tally3": tally3, "tally4": tally4,
              "label": label, "address": address}

    if cam_ip:
        old = state.tally_state.get(cam_ip, {})

        # C: record PGM transitions for most-used ranking
        if pgm != old.get("pgm", False):
            _write_tally_event(cam_ip, "tally_pgm_on" if pgm else "tally_pgm_off", label)

        # C: record PVW transitions
        if pvw != old.get("pvw", False):
            _write_tally_event(cam_ip, "tally_pvw_on" if pvw else "tally_pvw_off", label)

        state.tally_state[cam_ip] = entry
        logger.debug(f"tsl {version}: addr={address} → {cam_ip}  pgm={pgm} pvw={pvw} label={label!r}")
    else:
        # Store by address so the UI can show unmapped tallies
        state.tally_state[f"unmapped:{address}"] = entry
        logger.debug(f"tsl {version}: unmapped addr={address}  pgm={pgm} pvw={pvw}")


class _TSLProtocol(asyncio.DatagramProtocol):
    def __init__(self, pgm_bit: int, pvw_bit: int):
        self._pgm_bit = pgm_bit
        self._pvw_bit = pvw_bit

    def datagram_received(self, data: bytes, addr: tuple) -> None:
        if len(data) < 2:
            return
        # Detect version: v5.0 packets typically start with a 2-byte screen
        # index and are larger than 18 bytes; v3.1 is exactly 18 bytes.
        # Heuristic: packets >= _V50_HEADER + _V50_DISPLAY bytes may be v5.0.
        if len(data) >= _V50_HEADER + _V50_DISPLAY:
            # Attempt v5.0 parse; fall back to v3.1 on obvious mismatch
            data_length = struct.unpack_from("<I", data, 2)[0]
            if data_length + _V50_HEADER == len(data) and data_length % _V50_DISPLAY == 0:
                _parse_v50(data)
                return
        _parse_v31(data, self._pgm_bit, self._pvw_bit)

    def error_received(self, exc: Exception) -> None:
        logger.warning(f"tsl: UDP error: {exc}")

    def connection_lost(self, exc: Exception | None) -> None:
        logger.info(f"tsl: transport closed")


_transport: asyncio.BaseTransport | None = None


def is_listening() -> bool:
    return _transport is not None


async def run(port: int = DEFAULT_PORT, pgm_bit: int = 1, pvw_bit: int = 0) -> None:
    """
    Bind a UDP socket and receive TSL tally datagrams indefinitely.
    Designed to run as a background asyncio task.

    pgm_bit / pvw_bit: which tally bit (0-3) is Program / Preview at your facility.
    Ross/common default: pgm_bit=1, pvw_bit=0.
    """
    global _transport
    loop = asyncio.get_running_loop()
    try:
        _transport, _ = await loop.create_datagram_endpoint(
            lambda: _TSLProtocol(pgm_bit, pvw_bit),
            local_addr=("0.0.0.0", port),
        )
        logger.info(f"tsl: listening on UDP :{port}  pgm=bit{pgm_bit} pvw=bit{pvw_bit}")
        await asyncio.get_event_loop().create_future()   # run until cancelled
    except asyncio.CancelledError:
        pass
    except OSError as e:
        logger.error(f"tsl: failed to bind UDP :{port} — {e}")
    finally:
        if _transport:
            _transport.close()
            _transport = None
