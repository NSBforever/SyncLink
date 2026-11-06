"""Runtime configuration. Every value can be overridden with an environment variable."""
import os
import platform
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT / "frontend"

PORT = int(os.environ.get("SYNCLINK_PORT", "8765"))
# 0.0.0.0 so the iPhone can reach us over Wi-Fi; the LAN guard rejects non-private clients.
BIND = os.environ.get("SYNCLINK_BIND", "0.0.0.0")
# Force the address encoded in the QR code (useful with several network adapters).
ADVERTISE_IP = os.environ.get("SYNCLINK_IP") or None
DATA_DIR = Path(os.environ.get("SYNCLINK_DATA_DIR") or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SyncLink")
PC_NAME = os.environ.get("COMPUTERNAME") or platform.node() or "Windows PC"

PAIRING_TTL = 300          # seconds a dashboard QR code stays valid
LINK_TTL = 600             # seconds a Home Screen hand-off code stays valid
MAX_TEXT_CHARS = 1_000_000 # ~1 MB of text per clip
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_BODY_BYTES = MAX_IMAGE_BYTES + 1024
HISTORY_SIZE = 30
PREVIEW_CHARS = 80
POLL_INTERVAL = 0.25       # clipboard sequence-number poll, seconds
COOKIE = "synclink_device"
COOKIE_MAX_AGE = 365 * 24 * 3600
