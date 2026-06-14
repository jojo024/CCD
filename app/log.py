import asyncio
import logging
from datetime import datetime
from logging.handlers import RotatingFileHandler

from app.config import LOG_FILE
import app.state as state

_formatter = logging.Formatter("[%(asctime)s] [%(levelname)s] %(message)s")

_file_handler = RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=3)
_file_handler.setFormatter(_formatter)

_console_handler = logging.StreamHandler()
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
