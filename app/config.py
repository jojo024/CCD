import os
import sys

if getattr(sys, "frozen", False):
    # Running as a PyInstaller --onefile bundle.
    # Read-only bundled assets (static/) are extracted by the
    # bootloader into a temporary _MEIPASS directory on each launch.
    # Writable runtime data (ccd.db, logs/, snapshots/) must live next to the
    # executable so they survive restarts.
    _assets = sys._MEIPASS
    BASE_DIR = os.path.dirname(sys.executable)
else:
    _assets = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    BASE_DIR = _assets

STATIC_DIR = os.path.join(_assets, "static")
# Optional first-run seed. Site-specific, so it is not committed or bundled:
# put it next to the executable (or in the project root when running from source).
CSV_FILE = os.path.join(BASE_DIR, "CameraSetup.csv")
SNAPSHOT_DIR = os.path.join(BASE_DIR, "snapshots")
LOG_DIR = os.path.join(BASE_DIR, "logs")
LOG_FILE = os.path.join(LOG_DIR, "system.log")

os.makedirs(SNAPSHOT_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

CAMERA_POLL_INTERVAL = 10   # seconds between status polls
CAMERA_STATUS_TTL = 10      # seconds before a cached ping is stale
CAMERA_INFO_TTL = 3600      # 1 hour cache for model/version info
FAILURE_THRESHOLD = 3       # consecutive failures before marking offline

format_hex_map: dict[str, str] = {
    "720/59.94p": "01",  "720/50p": "02",
    "1080/59.94i": "04", "1080/50i": "05",
    "1080/29.97psF": "07", "1080/25psF": "08", "1080/23.98psF": "0A",
    "1080/59.94p": "10", "1080/50p": "11",
    "1080/29.97p": "14", "1080/25p": "15",
    "1080/23.98p (over 59.94i/p)": "16",
    "2160/29.97p": "17", "2160/25p": "18",
    "2160/59.94p": "19", "2160/50p": "1A",
    "2160/23.98p": "1B", "2160/24p": "21",
    "1080/24p": "22",    "1080/23.98p": "23",
}

freq_domain_map: dict[str, str] = {
    "01": "0", "04": "0", "07": "0", "0A": "0", "10": "0",
    "14": "0", "16": "0", "17": "0", "19": "0", "1B": "0",
    "02": "1", "05": "1", "08": "1", "11": "1", "15": "1",
    "18": "1", "1A": "1",
    "21": "2", "22": "2",
    "23": "3",
}
