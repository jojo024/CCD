from app.cameras.base import CameraDriver
from app.cameras.panasonic import PanasonicDriver
from app.cameras.sony import SonyDriver
from app.cameras.blackmagic import BlackmagicDriver

_registry: dict[str, CameraDriver] = {
    "panasonic": PanasonicDriver(),
    "sony": SonyDriver(),
    "blackmagic": BlackmagicDriver(),
}


def get_driver(camera_type: str) -> CameraDriver:
    """
    Return the driver instance for a given camera_type string.
    camera_type matches Camera.camera_type in the DB.
    Raises ValueError for unregistered types.
    """
    driver = _registry.get(camera_type)
    if driver is None:
        raise ValueError(f"No driver registered for camera type: '{camera_type}'")
    return driver


def registered_types() -> list[str]:
    return list(_registry.keys())
