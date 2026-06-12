from app.cameras.base import CameraDriver
from app.cameras.panasonic import PanasonicDriver

_registry: dict[str, CameraDriver] = {
    "panasonic": PanasonicDriver(),
    # "sony": SonyDriver(),          # added in Step 5
    # "blackmagic": BlackmagicDriver(),  # added in Step 5
}


def get_driver(camera_type: str) -> CameraDriver:
    """
    Return the driver instance for a given camera_type string.
    camera_type matches the value stored in Camera.camera_type (DB column).
    Raises ValueError for unknown types.
    """
    driver = _registry.get(camera_type)
    if driver is None:
        raise ValueError(f"No driver registered for camera type: '{camera_type}'")
    return driver


def registered_types() -> list[str]:
    return list(_registry.keys())
