import aiohttp
from urllib.parse import quote
import asyncio

# --- Command Builder ---

def build_pan_tilt_command(pan: int, tilt: int) -> str:
    """
    Build absolute pan/tilt command.
    Each value must be in hex (4 digits), range: 0000–FFFF
    Center is 8000.
    """
    pan_hex = f"{pan:04X}"
    tilt_hex = f"{tilt:04X}"
    return f"#APC{pan_hex}{tilt_hex}"

def build_zoom_command(level: int) -> str:
    """
    Zoom control. 00 (wide) → 99 (tele)
    """
    return f"#Z{level:02d}"

def build_white_balance_command(mode: int) -> str:
    """
    WB Mode: 0 = Auto, 1 = ATW, 2 = Manual...
    """
    return f"AWB:{mode}"

# --- Presets/Macros ---

PRESET_COMMANDS = {
    "move_to_home": {
        "type": "ptz",
        "cmd": build_pan_tilt_command(0x8000, 0x8000)
    },
    "zoom_in_full": {
        "type": "ptz",
        "cmd": build_zoom_command(0)
    },
    "zoom_out_full": {
        "type": "ptz",
        "cmd": build_zoom_command(99)
    },
    "white_balance_auto": {
        "type": "cam",
        "cmd": build_white_balance_command(0)
    },
    "color_bar_on": {
        "type": "cam",
        "cmd": "DCB:1"
    },
    "color_bar_off": {
        "type": "cam",
        "cmd": "DCB:0"
    }
}

def get_preset_command(name):
    return PRESET_COMMANDS.get(name)

# --- Model Profile (future use) ---

MODEL_CAPABILITIES = {
    "AW-UE150": {
        "ptz": True,
        "color_control": True,
        "zoom": True,
        "wb_modes": [0, 1, 2]
    }
    # Add more models here later
}

def supports(model, feature):
    return MODEL_CAPABILITIES.get(model, {}).get(feature, False)

# --- Async Command Sender ---

async def send_command(ip: str, command_str: str):
    if not ip or not command_str:
        return {"error": "Missing IP or command"}

    is_ptz = command_str.startswith("#")
    encoded = quote(command_str, safe="")
    endpoint = "aw_ptz" if is_ptz else "aw_cam"
    url = f"http://{ip}/cgi-bin/{endpoint}?cmd={encoded}&res=1"

    try:
        async with aiohttp.ClientSession() as sess:
            async with sess.get(url, timeout=3) as r:
                text = await r.text()
                return {"status": "success", "response": text.strip()}
    except asyncio.TimeoutError:
        return {"error": "timeout"}
    except Exception as e:
        return {"error": "request failed", "details": str(e)}