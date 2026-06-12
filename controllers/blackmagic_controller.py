"""
Blackmagic Design camera command translator.

Converts generic command dicts into JSON strings consumed by BlackmagicDriver.send_command().
Command format: '{"method": "PUT", "path": "/control/api/v1/...", "body": {...}}'

BMD REST v1 reference: documentation/RESTAPIforBlackmagicCameras.pdf
"""

import json


class BlackmagicController:
    def translate(self, command: dict) -> str:
        t = command.get("type")
        action = command.get("action")
        value = command.get("value")

        if t == "move":
            if action == "zoom":
                # value: 0.0 (wide) to 1.0 (tele)
                normalised = max(0.0, min(1.0, float(value) / 100))
                return json.dumps({
                    "method": "PUT",
                    "path": "/control/api/v1/lens/zoom",
                    "body": {"normalised": normalised},
                })
            if action == "focus":
                normalised = max(0.0, min(1.0, float(value) / 100))
                return json.dumps({
                    "method": "PUT",
                    "path": "/control/api/v1/lens/focus",
                    "body": {"normalised": normalised},
                })

        if t == "exposure":
            if action == "iris":
                normalised = max(0.0, min(1.0, float(value) / 100))
                return json.dumps({
                    "method": "PUT",
                    "path": "/control/api/v1/lens/iris",
                    "body": {"normalised": normalised},
                })
            if action == "gain":
                return json.dumps({
                    "method": "PUT",
                    "path": "/control/api/v1/video/gain",
                    "body": {"gain": int(value)},
                })
            if action == "shutter":
                return json.dumps({
                    "method": "PUT",
                    "path": "/control/api/v1/video/shutterAngle",
                    "body": {"shutterAngle": int(value)},
                })

        if t == "color":
            if action == "wb":
                return json.dumps({
                    "method": "PUT",
                    "path": "/control/api/v1/video/whiteBalance",
                    "body": {"whiteBalance": int(value)},
                })

        if t == "transport":
            if action == "record":
                return json.dumps({
                    "method": "PUT",
                    "path": "/control/api/v1/transports/0/record",
                    "body": {"enable": bool(value)},
                })

        if t == "query":
            # Pass-through GET queries
            return json.dumps({"method": "GET", "path": f"/control/api/v1/{action}"})

        raise ValueError(f"BlackmagicController: unsupported command {command}")
