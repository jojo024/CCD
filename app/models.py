from pydantic import BaseModel


class ControllerCommand(BaseModel):
    type: str
    action: str | None = None
    value: int | str | None = None


class CameraRequest(BaseModel):
    ip: str
    controller: str
    camera: str
    command: ControllerCommand
