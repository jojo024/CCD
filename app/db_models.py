import time
from typing import Optional
from sqlmodel import Field, SQLModel


class User(SQLModel, table=True):
    """Application user — stores credentials and role for access control.

    role: "admin" — full access to everything; "user" — allowed_pages controls access.
    allowed_pages: JSON array of page IDs the user can see/use (ignored for admin role).
    """
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(unique=True, index=True)
    password_hash: str
    role: str = Field(default="user")  # "admin" or "user"
    allowed_pages: str = Field(default='["dashboard","heatmap","monitoring"]')


class AppSetting(SQLModel, table=True):
    """Key-value store for application settings (Technitium, discovery, etc.)."""
    key: str = Field(primary_key=True)
    value: str = ""


# Maps raw 'Cam Type' CSV values to driver keys used in app/cameras/__init__.py
CAM_TYPE_TO_DRIVER: dict[str, str] = {
    # CSV / user-set values
    "150": "panasonic",   # AW-UE150
    "70":  "panasonic",   # AW-UE70
    "130": "panasonic",   # AW-HE130
    "140": "panasonic",   # AW-HR140
    "FR7": "sony",        # Sony FR7
    "MICRO": "blackmagic",
    "BMD": "blackmagic",
    # Auto-detected shorthands written by detection.py
    "panasonic":  "panasonic",
    "sony":       "sony",
    "blackmagic": "blackmagic",
}


class CameraEvent(SQLModel, table=True):
    """
    Persistent log of camera state transitions and tally events.
    Used for uptime calculation, incident history, and most-used ranking.

    event_type values:
      online          — camera responded to ping after being offline (or first seen)
      offline         — camera stopped responding (after FAILURE_THRESHOLD pings)
      tally_pgm_on    — TSL: camera PGM tally activated
      tally_pgm_off   — TSL: camera PGM tally deactivated
      tally_pvw_on    — TSL: camera PVW tally activated
      tally_pvw_off   — TSL: camera PVW tally deactivated
    """
    id: Optional[int] = Field(default=None, primary_key=True)
    ip: str = Field(index=True)
    event_type: str = Field(index=True)
    ts: float = Field(default_factory=time.time, index=True)
    extra: str = ""   # JSON — latency for online events, label for tally events


class Camera(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)

    # Identity
    ip: str = Field(index=True)          # URL/hostname used for all HTTP calls
    number: str = ""                      # CAM NUMBER from CSV
    name: str = ""                        # NAME from CSV
    location: str = Field(index=True)    # LOCATION group

    # Driver routing
    camera_type: str = Field(default="panasonic", index=True)
    model_hint: str = ""                  # Raw 'Cam Type' value from CSV ("150")

    # Physical
    colour: str = ""
    active: bool = True

    # LRC routing (null when not used)
    lrc_destination_id: Optional[int] = None
    lrc_source_id: Optional[int] = None

    # Item 5: maintenance mode — suppresses offline alerts and shows differently on dashboard
    maintenance: bool = False

    # Per-camera credentials:
    #   auth_token — Bearer token for BMD REST API (set on camera web UI under Device Access)
    #   username / password — HTTP Digest auth for Sony FR7 and Panasonic admin operations
    auth_token: str = ""
    username: str = ""
    password: str = ""

    # Cached from live camera — updated by periodic_status_update
    model: str = ""
    title: str = ""
    version: str = ""
    fmt: str = ""

    def __setattr__(self, name: str, value: object) -> None:
        if name == "ip" and isinstance(value, str):
            value = value.lower()
        super().__setattr__(name, value)


