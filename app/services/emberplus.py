"""
Ember+ bridge — Python side.

Spawns bridge/emberplus_bridge.js as a child process and communicates
over stdin/stdout using newline-delimited JSON.

The Node.js process owns the Ember+ TCP connection. This module:
  - Starts/stops the subprocess
  - Reads crosspoint events from stdout and updates state
  - Forwards take commands to stdin

Environment (passed to subprocess):
  EMBER_HOST      Ember+ provider IP
  EMBER_PORT      TCP port (default 9000)
  EMBER_PATH      Dot-separated node path to the matrix object (e.g. "1.1")

Node.js dependencies (bridge/):
  npm install node-emberplus
"""

import asyncio
import json
import os
import sys

import app.state as state
from app.log import logger

RECONNECT_DELAY = 5.0
BRIDGE_SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "bridge", "emberplus_bridge.js"
)

_proc: asyncio.subprocess.Process | None = None


async def _read_loop(proc: asyncio.subprocess.Process) -> None:
    """Read JSON lines from the subprocess stdout and dispatch events."""
    assert proc.stdout is not None
    while True:
        line = await proc.stdout.readline()
        if not line:
            break
        try:
            msg = json.loads(line.decode().strip())
        except json.JSONDecodeError:
            continue

        mtype = msg.get("type")

        if mtype == "connected":
            state.routing_connected["emberplus"] = True
            logger.info("emberplus: provider connected")

        elif mtype == "disconnected":
            state.routing_connected["emberplus"] = False
            logger.warning("emberplus: provider disconnected")

        elif mtype == "crosspoint":
            level  = int(msg.get("level", 0))
            dest   = int(msg.get("dest", 0))
            source = int(msg.get("source", 0))
            state.crosspoint_map[(level, dest)] = source
            cam_ip = state.router_source_map.get(source)
            if cam_ip:
                logger.info(f"emberplus: {cam_ip} → dest {dest} (level {level})")
            else:
                logger.debug(f"emberplus: xpt level={level} src={source} → dst={dest}")

        elif mtype == "error":
            logger.warning(f"emberplus: {msg.get('message')}")


async def take(level: int, source: int, dest: int) -> bool:
    """Forward a take command to the Node.js bridge via stdin."""
    global _proc
    if _proc is None or _proc.stdin is None:
        return False
    try:
        cmd = json.dumps({"type": "take", "level": level, "source": source, "dest": dest})
        _proc.stdin.write((cmd + "\n").encode())
        await _proc.stdin.drain()
        return True
    except Exception as e:
        logger.warning(f"emberplus: take failed: {e}")
        return False


def is_connected() -> bool:
    return state.routing_connected.get("emberplus", False)


async def run(host: str, port: int = 9000, matrix_path: str = "") -> None:
    """
    Launch and supervise the Ember+ Node.js bridge subprocess.
    Restarts automatically on exit. Intended as a background task.
    """
    global _proc

    if not os.path.exists(BRIDGE_SCRIPT):
        logger.error(f"emberplus: bridge script not found at {BRIDGE_SCRIPT} — skipping")
        return

    # Check node is available
    node_bin = "node"

    env = {**os.environ, "EMBER_HOST": host, "EMBER_PORT": str(port)}
    if matrix_path:
        env["EMBER_PATH"] = matrix_path

    while True:
        try:
            logger.info(f"emberplus: starting bridge → {host}:{port}")
            _proc = await asyncio.create_subprocess_exec(
                node_bin, BRIDGE_SCRIPT,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
            # Log stderr in background
            asyncio.create_task(_log_stderr(_proc))

            await _read_loop(_proc)
            await _proc.wait()

        except asyncio.CancelledError:
            if _proc:
                _proc.terminate()
            break
        except Exception as e:
            logger.warning(f"emberplus: bridge error: {e}")
        finally:
            state.routing_connected["emberplus"] = False
            _proc = None

        logger.info(f"emberplus: restarting in {RECONNECT_DELAY}s")
        await asyncio.sleep(RECONNECT_DELAY)


async def _log_stderr(proc: asyncio.subprocess.Process) -> None:
    assert proc.stderr is not None
    while True:
        line = await proc.stderr.readline()
        if not line:
            break
        logger.debug(f"emberplus[node]: {line.decode().rstrip()}")
