"""
Sony FR7 command translator.

Converts generic command dicts into JSON strings consumed by SonyDriver.send_command().
Command format: '{"path": "/command/...", "params": {"key": "val"}}'
"""

import json


class SonyController:
    def translate(self, command: dict) -> str:
        t = command.get("type")
        action = command.get("action")
        value = command.get("value")

        if t == "move":
            if action == "pan":
                return json.dumps({"path": "/command/ptzf.cgi", "params": {"pan": str(value)}})
            if action == "tilt":
                return json.dumps({"path": "/command/ptzf.cgi", "params": {"tilt": str(value)}})
            if action == "zoom":
                return json.dumps({"path": "/command/ptzf.cgi", "params": {"zoom": str(value)}})

        if t == "preset":
            return json.dumps({"path": "/command/presetposition.cgi", "params": {"PresetCall": str(value)}})

        if t == "color":
            # White balance mode: 0=auto, 1=indoor, 2=outdoor, etc.
            return json.dumps({"path": "/command/camera.cgi", "params": {"WhiteBalance": str(value)}})

        raise ValueError(f"SonyController: unsupported command {command}")
