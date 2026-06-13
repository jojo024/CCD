"""
SW-P08 (Pro-Bel / Evertz Switcher Protocol 08) asyncio client.

Maintains a persistent TCP connection to a routing matrix, handles
unsolicited crosspoint updates, and exposes take() / disconnect() commands.

Frame format (DLE-stuffed):
    DLE STX [CMD] [PAYLOAD...] [XOR_CHECKSUM] DLE ETX

    DLE = 0x10   STX = 0x02   ETX = 0x03
    Byte-stuffing: any 0x10 inside CMD / PAYLOAD / CHECKSUM → 0x10 0x10

Crosspoint addresses are 0-based integers; most matrices are level 0 = video.
"""

import asyncio
import json

import app.state as state
from app.log import logger

# Protocol constants
DLE = 0x10
STX = 0x02
ETX = 0x03

# Message types
CMD_INTERROGATE      = 0x05   # Request current crosspoint(s)
CMD_INTERROGATE_RESP = 0x06   # Matrix response to interrogate
CMD_CONNECT          = 0x0A   # Take: route source → dest
CMD_CONNECT_ACK      = 0x0B   # Matrix acknowledges take
CMD_DISCONNECT       = 0x0C   # Remove a crosspoint
CMD_CROSSPOINT       = 0x0D   # Unsolicited crosspoint update from matrix

RECONNECT_DELAY = 5.0

# Module-level writer — None when disconnected
_writer: asyncio.StreamWriter | None = None


# ── Frame building ────────────────────────────────────────────────────────────

def _stuff(data: bytes) -> bytes:
    """Escape every DLE byte in data as DLE DLE."""
    out = bytearray()
    for b in data:
        out.append(b)
        if b == DLE:
            out.append(DLE)
    return bytes(out)


def _xor(cmd: int, payload: bytes) -> int:
    cs = cmd
    for b in payload:
        cs ^= b
    return cs & 0xFF


def _frame(cmd: int, payload: bytes) -> bytes:
    inner = bytes([cmd]) + payload
    cs = _xor(cmd, payload)
    return bytes([DLE, STX]) + _stuff(inner) + _stuff(bytes([cs])) + bytes([DLE, ETX])


def _take_frame(level: int, source: int, dest: int, matrix: int = 0) -> bytes:
    payload = bytes([
        matrix,
        level,
        (source >> 8) & 0xFF, source & 0xFF,
        (dest   >> 8) & 0xFF, dest   & 0xFF,
    ])
    return _frame(CMD_CONNECT, payload)


def _interrogate_frame(level: int, dest: int, matrix: int = 0) -> bytes:
    payload = bytes([matrix, level, (dest >> 8) & 0xFF, dest & 0xFF])
    return _frame(CMD_INTERROGATE, payload)


# ── Frame parsing ─────────────────────────────────────────────────────────────

def _unstuff(data: bytearray) -> bytearray:
    """Remove DLE byte-stuffing from a raw payload slice."""
    out = bytearray()
    i = 0
    while i < len(data):
        b = data[i]
        out.append(b)
        if b == DLE and i + 1 < len(data) and data[i + 1] == DLE:
            i += 2
        else:
            i += 1
    return out


def _extract_frames(buf: bytearray) -> tuple[list[tuple[int, bytes]], bytearray]:
    """
    Pull all complete frames out of buf.
    Returns ([(cmd, payload), ...], remaining_buf).
    """
    frames: list[tuple[int, bytes]] = []

    while True:
        # Find DLE STX
        start = -1
        for i in range(len(buf) - 1):
            if buf[i] == DLE and buf[i + 1] == STX:
                start = i
                break
        if start == -1:
            break

        # Find DLE ETX after start+2, skipping DLE DLE pairs
        j = start + 2
        raw = bytearray()
        found_end = False
        while j < len(buf) - 1:
            if buf[j] == DLE:
                nxt = buf[j + 1]
                if nxt == ETX:
                    found_end = True
                    j += 2
                    break
                elif nxt == DLE:
                    raw.append(DLE)
                    j += 2
                    continue
            raw.append(buf[j])
            j += 1

        if not found_end:
            break  # incomplete frame — wait for more data

        if len(raw) >= 2:            # need at least cmd + checksum
            cmd     = raw[0]
            payload = bytes(raw[1:-1])   # strip cmd and trailing checksum byte
            frames.append((cmd, payload))

        buf = buf[j:]

    return frames, buf


# ── Crosspoint handling ───────────────────────────────────────────────────────

def _handle_crosspoint(payload: bytes) -> None:
    if len(payload) < 5:
        return
    level  = payload[1] if len(payload) > 1 else 0
    source = (payload[2] << 8) | payload[3]
    dest   = (payload[4] << 8) | payload[5] if len(payload) >= 6 else payload[4]

    state.crosspoint_map[(level, dest)] = source
    logger.debug(f"swp08: xpt level={level} src={source} → dst={dest}")

    cam_ip = state.router_source_map.get(source)
    if cam_ip:
        logger.info(f"swp08: {cam_ip} now routed to dest {dest} (level {level})")


# ── Public API ────────────────────────────────────────────────────────────────

async def take(level: int, source: int, dest: int, matrix: int = 0) -> bool:
    """Send a take (connect) command. Returns False if not connected."""
    global _writer
    if _writer is None:
        return False
    try:
        _writer.write(_take_frame(level, source, dest, matrix))
        await _writer.drain()
        logger.info(f"swp08: take level={level} src={source} → dst={dest}")
        return True
    except Exception as e:
        logger.warning(f"swp08: take failed: {e}")
        return False


async def interrogate(level: int, dest: int, matrix: int = 0) -> bool:
    """Request the current source for a destination."""
    global _writer
    if _writer is None:
        return False
    try:
        _writer.write(_interrogate_frame(level, dest, matrix))
        await _writer.drain()
        return True
    except Exception as e:
        logger.warning(f"swp08: interrogate failed: {e}")
        return False


def is_connected() -> bool:
    return _writer is not None


# ── Background service ────────────────────────────────────────────────────────

async def run(host: str, port: int = 2008) -> None:
    """
    Persistent SW-P08 connection loop. Reconnects on failure.
    Intended to run as an asyncio background task from main.py lifespan.
    """
    global _writer

    while True:
        try:
            logger.info(f"swp08: connecting to {host}:{port}")
            reader, _writer = await asyncio.open_connection(host, port)
            state.routing_connected["swp08"] = True
            logger.info("swp08: connected")

            buf = bytearray()
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    raise ConnectionResetError("swp08: server closed connection")
                buf.extend(chunk)
                frames, buf = _extract_frames(buf)
                for cmd, payload in frames:
                    if cmd in (CMD_CROSSPOINT, CMD_INTERROGATE_RESP):
                        _handle_crosspoint(payload)
                    elif cmd == CMD_CONNECT_ACK:
                        logger.debug("swp08: take ACK")

        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.warning(f"swp08: {e}")
        finally:
            state.routing_connected["swp08"] = False
            _writer = None

        logger.info(f"swp08: reconnecting in {RECONNECT_DELAY}s")
        await asyncio.sleep(RECONNECT_DELAY)
