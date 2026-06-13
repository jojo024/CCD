import logging
from controllers import panasonic_controller
from controllers.sony_controller import SonyController
from controllers.blackmagic_controller import BlackmagicController
from app.cameras import get_driver

logger = logging.getLogger("uvicorn")

_controller_map = {
    "panasonic": panasonic_controller,
    "sony": SonyController(),
    "blackmagic": BlackmagicController(),
}


async def route_command(payload: dict) -> dict:
    ctrl_name = payload["controller"]
    cam_type  = payload["camera"]
    ip        = payload["ip"]
    ctrl_cmd  = payload["command"]

    logger.info(f"Routing command to {ip} via {ctrl_name}/{cam_type}: {ctrl_cmd}")

    translator = _controller_map.get(ctrl_name)
    if translator is None:
        logger.error(f"Unknown controller: {ctrl_name}")
        return {"error": f"Unsupported controller: {ctrl_name}"}

    try:
        driver = get_driver(cam_type)
    except ValueError as e:
        logger.error(str(e))
        return {"error": str(e)}

    try:
        cmd_str = translator.translate(ctrl_cmd)
        logger.debug(f"Translated: {cmd_str}")
        result = await driver.send_command(ip, cmd_str)
        logger.info(f"Result for {ip}: {result}")
        return result
    except Exception as e:
        logger.exception(f"Error routing to {ip}: {e}")
        return {"error": str(e)}
