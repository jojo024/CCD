import asyncio
import io
import logging
import sys
from datetime import datetime
from logging.handlers import RotatingFileHandler

from app.config import LOG_FILE
import app.state as state

_formatter = logging.Formatter("[%(asctime)s] [%(levelname)s] %(message)s")

_file_handler = RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
_file_handler.setFormatter(_formatter)

# Wrap stderr in a UTF-8 TextIOWrapper so box-drawing characters and other
# non-ASCII output render correctly on Windows cp1252 consoles.
_stderr_utf8 = (
    io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace", line_buffering=True)
    if hasattr(sys.stderr, "buffer")
    else sys.stderr
)
_console_handler = logging.StreamHandler(_stderr_utf8)
_console_handler.setFormatter(_formatter)

logger = logging.getLogger("uvicorn")
logger.setLevel(logging.INFO)
logger.handlers.clear()
logger.addHandler(_file_handler)
logger.addHandler(_console_handler)


async def broadcast_log(message: str) -> None:
    clients = state.log_clients.copy()
    if not clients:
        return
    results = await asyncio.gather(
        *[ws.send_text(message) for ws in clients],
        return_exceptions=True,
    )
    for ws, result in zip(clients, results):
        if isinstance(result, Exception):
            state.log_clients.discard(ws)


def log_event(action: str, details: str) -> None:
    entry = f"{datetime.now().isoformat()} | {action} | {details}"
    logger.info(entry)
    try:
        asyncio.get_running_loop().create_task(broadcast_log(entry))
    except RuntimeError:
        pass


def log_error(action: str, details: str) -> None:
    entry = f"{datetime.now().isoformat()} | {action} | {details}"
    logger.error(entry)
    try:
        asyncio.get_running_loop().create_task(broadcast_log(entry))
    except RuntimeError:
        pass
