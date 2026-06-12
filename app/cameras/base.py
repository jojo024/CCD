from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class CameraInfo:
    """Metadata returned by a camera's info query."""
    model: str = ""
    title: str = ""
    version: str = ""
    fmt: str = ""   # current video format hex (e.g. "10" = 1080/59.94p)


class CameraDriver(ABC):
    """
    Abstract interface every camera type must implement.

    Adding a new camera type (Sony, Blackmagic, etc.) means subclassing this
    and registering the instance in app/cameras/__init__.py.

    Drivers are stateless — all runtime state (caches, locks) lives in
    app/state.py and is managed by the service layer, not the driver.
    """

    @abstractmethod
    async def ping(self, ip: str) -> tuple[bool, int | None]:
        """
        Check reachability. Returns (is_online, latency_ms).
        latency_ms is None when offline.
        """
        ...

    @abstractmethod
    async def send_command(self, ip: str, command: str) -> dict:
        """
        Send a pre-built protocol string to the camera.
        The string is produced by the matching CommandTranslator.
        Returns {"status": "success", "response": ...} or {"error": ...}.
        """
        ...

    @abstractmethod
    async def get_info(self, ip: str) -> CameraInfo:
        """
        Query model name, title, firmware version, and current video format.
        Returns an empty CameraInfo on failure — never raises.
        """
        ...

    @abstractmethod
    async def get_snapshot(self, ip: str) -> bytes | None:
        """
        Capture a single JPEG frame from the camera.
        Returns raw JPEG bytes, or None on failure.
        """
        ...

    @abstractmethod
    async def sync_time(self, ip: str, username: str, password: str) -> bool:
        """
        Set the camera clock to the current system time.
        Returns True on success, False on failure.
        """
        ...


class CommandTranslator(ABC):
    """
    Abstract interface for command translators (controllers).
    A translator converts a generic command dict into a camera-protocol string.
    """

    @abstractmethod
    def translate(self, command: dict) -> str:
        """
        Convert a generic command dict to a protocol command string.
        Raises ValueError for unsupported commands.
        """
        ...
