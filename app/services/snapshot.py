import io
import os
from PIL import Image

from app.cameras import get_driver
from app.config import SNAPSHOT_DIR
from app.log import log_event


async def async_download_snapshot(ip: str, camera_type: str = "panasonic") -> str | None:
    """
    Download a JPEG snapshot via the camera's driver and save it to SNAPSHOT_DIR.
    Returns the saved file path, or None on failure.
    """
    try:
        driver = get_driver(camera_type)
        jpeg_bytes = await driver.get_snapshot(ip)
        if jpeg_bytes:
            image = Image.open(io.BytesIO(jpeg_bytes))
            out_path = os.path.join(SNAPSHOT_DIR, f"{ip}.jpg")
            image.save(out_path, "JPEG")
            return out_path
    except Exception as e:
        log_event("SnapshotError", f"{ip} - {e}")
    return None
