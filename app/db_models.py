from typing import Optional
from sqlmodel import Field, SQLModel


class AppSetting(SQLModel, table=True):
    """Key-value store for application settings (Technitium, discovery, etc.)."""
    key: str = Field(primary_key=True)
    value: str = ""


# Maps raw 'Cam Type' CSV values to driver keys used in app/cameras/__init__.py
CAM_TYPE_TO_DRIVER: dict[str, str] = {
    "150": "panasonic",   # AW-UE150
    "70":  "panasonic",   # AW-UE70
    "130": "panasonic",   # AW-HE130
    "140": "panasonic",   # AW-HR140
    "FR7": "sony",        # Sony FR7 (future)
    "MICRO": "blackmagic", # BMD Studio Camera Micro (future)
    "BMD": "blackmagic",
}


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

    # Cached from live camera — updated by periodic_status_update
    model: str = ""
    title: str = ""
    version: str = ""
    fmt: str = ""
