from controllers import panasonic_controller
from cameras import panasonic as panasonic_camera
import logging
logger = logging.getLogger("uvicorn")

controller_map = {
    "panasonic": panasonic_controller
    # "sony": sony_controller, ...
}

camera_map = {
    "panasonic": panasonic_camera
    # "sony": sony_camera, ...
}

async def route_command(payload: dict):
    ctrl_name = payload["controller"]
    cam_name  = payload["camera"]
    ip        = payload["ip"]
    ctrl_cmd  = payload["command"]

    logger.info(f"Routing command to {ip} using {ctrl_name}/{cam_name}: {ctrl_cmd}")

    if ctrl_name not in controller_map or cam_name not in camera_map:
        logger.error(f"Unsupported controller or camera: {ctrl_name}/{cam_name}")
        return {"error": "Unsupported controller or camera"}

    try:
        cam_str = controller_map[ctrl_name].translate(ctrl_cmd)
        logger.debug(f"Translated command: {cam_str}")
        result = await camera_map[cam_name].send_command(ip, cam_str)
        logger.info(f"Command sent to {ip} - Result: {result}")
        return result
    except Exception as e:
        logger.exception(f"Error routing command to {ip}: {e}")
        return {"error": str(e)}