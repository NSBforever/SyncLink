"""Paired devices and settings, persisted as JSON. Only token *hashes* are stored; clipboard content never is."""
import json
import logging
import os
import secrets
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

log = logging.getLogger("synclink")

DEFAULT_SETTINGS = {"auto_sync": True, "images": True, "previews": True}


@dataclass
class Device:
    id: str
    name: str
    token_hashes: list[str] = field(default_factory=list)  # one per browser (Safari + Home Screen app)
    shortcut_hash: str | None = None                       # Bearer token used by Apple Shortcuts
    created: float = field(default_factory=time.time)
    last_seen: float | None = None
    last_sync: float | None = None


class Store:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / "state.json"
        self.settings = dict(DEFAULT_SETTINGS)
        self.devices: dict[str, Device] = {}
        self.last_ip: str | None = None  # the address phones last paired against
        try:
            raw = json.loads(self.path.read_text("utf-8"))
            self.last_ip = raw.get("last_ip") if isinstance(raw.get("last_ip"), str) else None
            self.settings.update({k: bool(v) for k, v in raw.get("settings", {}).items() if k in DEFAULT_SETTINGS})
            for d in raw.get("devices", []):
                dev = Device(**d)
                self.devices[dev.id] = dev
        except FileNotFoundError:
            pass
        except (ValueError, TypeError) as e:
            # Never overwrite it silently: keep the damaged file next to the new one for recovery.
            kept = self.path.with_name(f"state.corrupt-{int(time.time())}.json")
            os.replace(self.path, kept)
            log.error("state.json was unreadable (%s); kept it as %s and started without paired devices", type(e).__name__, kept.name)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"settings": self.settings, "last_ip": self.last_ip, "devices": [asdict(d) for d in self.devices.values()]}, indent=1), "utf-8")
        os.replace(tmp, self.path)

    def add_device(self, name: str, token_hash: str) -> Device:
        dev = Device(id=secrets.token_hex(8), name=name, token_hashes=[token_hash])
        self.devices[dev.id] = dev
        self.save()
        return dev

    def by_token(self, token_hash: str) -> Device | None:
        return next((d for d in self.devices.values() if token_hash in d.token_hashes), None)

    def by_shortcut(self, token_hash: str) -> Device | None:
        return next((d for d in self.devices.values() if d.shortcut_hash == token_hash), None)
