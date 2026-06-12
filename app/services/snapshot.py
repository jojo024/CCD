import io
import os
import aiohttp
from PIL import Image

from app.config import SNAPSHOT_DIR
from app.log import log_event


async def async_download_snapshot(ip: str) -> str | None:
    url = f"http://{ip}/cgi-bin/mjpeg?resolution=192x1080&quality=1"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                buffer = b""
                async for chunk in resp.content.iter_chunked(1024):
                    buffer += chunk
                    a = buffer.find(b"\xff\xd8")
                    b = buffer.find(b"\xff\xd9")
                    if a != -1 and b != -1:
                        jpg = buffer[a : b + 2]
                        image = Image.open(io.BytesIO(jpg))
                        out_path = os.path.join(SNAPSHOT_DIR, f"{ip}.jpg")
                        image.save(out_path, "JPEG")
                        return out_path
    except Exception as e:
        log_event("SnapshotError", f"{ip} - {e}")
    return None
