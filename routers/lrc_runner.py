import asyncio
import logging

from .LRC import lrc_listener
from ..router import route_command

logging.basicConfig(level=logging.INFO)

async def run_lrc_router():
    async for payload in lrc_listener():
        logging.info(f"Executing route_command for {payload['ip']}")
        try:
            result = await route_command(payload)
            logging.info(f"Command result: {result}")
        except Exception as e:
            logging.error(f"Command failed: {e}")

if __name__ == "__main__":
    asyncio.run(run_lrc_router())
