"""The sync engine.

One shared clipboard slot ("latest"), kept in memory only. Ordering rule: the Windows clipboard
sequence number is the clock. A Windows copy older than our last write to the Windows clipboard
is stale and never replaces newer content, so SyncLink's slot always matches the real clipboard.
"""
import asyncio
import hashlib
import io
import itertools
import logging
import time
from collections import deque
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageOps

from . import config
from .pairing import Pairing, qr_matrix
from .security import hash_token, new_token
from .store import DEFAULT_SETTINGS, Device, Store
from .websocket_manager import ConnectionManager

log = logging.getLogger("synclink")
Image.MAX_IMAGE_PIXELS = 40_000_000  # anything over 2x this raises DecompressionBombError
IMAGE_MIMES = {"PNG": "image/png", "JPEG": "image/jpeg", "GIF": "image/gif", "WEBP": "image/webp", "BMP": "image/bmp"}
MAX_TOKENS_PER_DEVICE = 5


class ClipboardWriteError(Exception):
    pass


@dataclass
class Clip:
    id: int
    kind: str          # "text" | "image"
    source: str        # "windows" or a device id
    source_name: str
    ts: float
    hash: str
    size: int          # characters for text, bytes for images
    text: str | None = None
    data: bytes | None = None
    mime: str | None = None
    width: int = 0
    height: int = 0

    def public(self, with_text: bool = True) -> dict:
        d = {k: getattr(self, k) for k in ("id", "kind", "source", "source_name", "ts", "size", "mime", "width", "height")}
        if with_text and self.kind == "text":
            d["text"] = self.text
        return d


def text_hash(text: str) -> str:
    return hashlib.sha256(b"t:" + text.encode("utf-8", "surrogatepass")).hexdigest()


def inspect_image(data: bytes) -> tuple[str, str, int, int]:
    """Validates an image. Returns (pixel_hash, mime, width, height).
    Hashing pixels (not bytes) lets a PNG sent from the phone match the DIB Windows hands back."""
    with Image.open(io.BytesIO(data)) as img:
        if img.format not in IMAGE_MIMES:
            raise ValueError("unsupported image format")
        mime = IMAGE_MIMES[img.format]
        img = ImageOps.exif_transpose(img)
        rgb = img.convert("RGB")
        digest = hashlib.sha256(f"i:{rgb.width}x{rgb.height}:".encode() + rgb.tobytes()).hexdigest()
        return digest, mime, rgb.width, rgb.height


@lru_cache(maxsize=4)
def _qr(url: str) -> tuple[str, ...]:
    return tuple(qr_matrix(url))


class SyncHub:
    def __init__(self, store: Store, conns: ConnectionManager, pairing: Pairing, clipboard, autostart, lan_ip_fn, pc_name: str, port: int):
        self.store, self.conns, self.pairing = store, conns, pairing
        self.clipboard, self.autostart, self.lan_ip_fn = clipboard, autostart, lan_ip_fn
        self.pc_name, self.port = pc_name, port
        self.ip = lan_ip_fn()
        self.address_changed_at: float | None = None
        self._note_address(self.ip)  # also catches a change made while SyncLink wasn't running
        self.version_fn = lambda: ""  # set by create_app: a fingerprint of the page files
        self.latest: Clip | None = None
        self.pc_seq = -1  # Windows clipboard sequence number of the newest state we know about
        self.history: deque[dict] = deque(maxlen=config.HISTORY_SIZE)
        self._ids = itertools.count(1)
        self._lock = asyncio.Lock()  # one ingest at a time: arrival order is final order

    # ---------------------------------------------------------------- auth
    def device_for(self, cookie_token: str | None, authorization: str | None) -> Device | None:
        if cookie_token:
            return self.store.by_token(hash_token(cookie_token))
        if authorization and authorization[:7].lower() == "bearer ":
            return self.store.by_shortcut(hash_token(authorization[7:].strip()))
        return None

    # ---------------------------------------------------------------- clips
    async def _make_clip(self, kind: str, payload, source: str, source_name: str) -> Clip:
        if kind == "text":
            if not isinstance(payload, str) or not payload:
                raise ValueError("empty text")
            if len(payload) > config.MAX_TEXT_CHARS:
                raise ValueError(f"text is longer than {config.MAX_TEXT_CHARS:,} characters")
            return Clip(next(self._ids), "text", source, source_name, time.time(), text_hash(payload), len(payload), text=payload)
        if len(payload) > config.MAX_IMAGE_BYTES:
            raise ValueError("image is too large")
        try:
            digest, mime, w, h = await asyncio.to_thread(inspect_image, payload)
        except Exception as e:  # PIL raises OSError / DecompressionBombError for junk
            raise ValueError("unsupported or damaged image") from e
        return Clip(next(self._ids), "image", source, source_name, time.time(), digest, len(payload), data=payload, mime=mime, width=w, height=h)

    async def from_windows(self, kind: str, payload, seq: int) -> str:
        """Called (on the event loop) when the Windows clipboard changed."""
        async with self._lock:
            if seq < self.pc_seq:
                return "superseded"
            self.pc_seq = seq
            if kind == "skipped":
                self._log("skipped", kind="text", source=self.pc_name, status="skipped", detail=payload)
                await self._changed()
                return "skipped"
            if kind == "image" and not self.store.settings["images"]:
                return "ignored"
            try:
                clip = await self._make_clip(kind, payload, "windows", self.pc_name)
            except Exception as e:
                self._log("skipped", kind=kind, source=self.pc_name, status="skipped", detail=str(e) if isinstance(e, ValueError) else "unreadable")
                await self._changed()
                return "skipped"
            if self.latest and self.latest.hash == clip.hash:
                return "duplicate"
            self.latest = clip
            delivered = await self.conns.broadcast_phones({"type": "clip", "clip": clip.public()})
            for dev_id in delivered:
                if dev_id in self.store.devices:
                    self.store.devices[dev_id].last_sync = clip.ts
            self._log("from_pc", clip=clip, detail=f"live on {len(delivered)}" if delivered else "waiting for iPhone")
            await self._changed(save=bool(delivered))
            return "ok"

    async def from_device(self, device: Device, kind: str, payload) -> dict:
        """A paired device sent content: put it on the Windows clipboard (raises ValueError / ClipboardWriteError)."""
        async with self._lock:
            if kind == "image" and not self.store.settings["images"]:
                raise ValueError("image sync is turned off on the PC")
            clip = await self._make_clip(kind, payload, device.id, device.name)
            try:
                self.pc_seq = await self.clipboard.write(kind, clip.text if kind == "text" else clip.data)
            except Exception as e:
                log.warning("Windows clipboard write failed: %s", type(e).__name__)
                self._log("to_pc", clip=clip, status="failed", detail="Windows clipboard was busy")
                await self._changed()
                raise ClipboardWriteError() from e
            device.last_sync = time.time()
            if self.latest and self.latest.hash == clip.hash:
                await self._changed(save=True, phones=False)
                return {"status": "duplicate", "id": self.latest.id}
            self.latest = clip
            await self.conns.broadcast_phones({"type": "clip", "clip": clip.public()})
            self._log("to_pc", clip=clip)
            await self._changed(save=True)
            return {"status": "ok", "id": clip.id}

    def clip_for(self, device: Device, clip_id: int | None = None) -> Clip | None:
        if not self.latest or (clip_id is not None and clip_id != self.latest.id):
            return None
        device.last_sync = time.time()
        return self.latest

    # ---------------------------------------------------------------- pairing & devices
    async def pair(self, code: str, name: str) -> tuple[Device, str] | None:
        pc = self.pairing.consume(code)
        if not pc:
            return None
        token = new_token()
        dev = self.store.devices.get(pc.device_id) if pc.device_id else None
        if dev:  # Home Screen hand-off: same device, extra browser token
            dev.token_hashes = (dev.token_hashes + [hash_token(token)])[-MAX_TOKENS_PER_DEVICE:]
            self.store.save()
            self._log("linked", kind="device", source=dev.name)
        else:
            dev = self.store.add_device(name, hash_token(token))
            self._log("paired", kind="device", source=dev.name)
        await self._changed()
        return dev, token

    def new_shortcut_token(self, device: Device) -> str:
        token = new_token()
        device.shortcut_hash = hash_token(token)
        self.store.save()
        return token

    async def revoke(self, device_id: str) -> bool:
        dev = self.store.devices.pop(device_id, None)
        if not dev:
            return False
        self.store.save()
        self.pairing.forget_device(device_id)
        await self.conns.close_device(device_id)
        self._log("removed", kind="device", source=dev.name)
        await self._changed()
        return True

    async def revoke_all(self) -> None:
        for dev_id in list(self.store.devices):
            await self.revoke(dev_id)

    async def phone_connected(self, dev: Device, ws) -> None:
        first = self.conns.add_phone(dev.id, ws)
        if first and (dev.last_seen is None or time.time() - dev.last_seen > 60):
            self._log("connected", kind="device", source=dev.name, detail="restored" if dev.last_seen else None)
        dev.last_seen = time.time()
        await ws.send_json(self.hello(dev))
        await self._changed(phones=False)

    async def phone_disconnected(self, dev: Device, ws) -> None:
        self.conns.remove_phone(dev.id, ws)
        if dev.id in self.store.devices:
            dev.last_seen = time.time()
            self.store.save()
        await self._changed(phones=False)

    # ---------------------------------------------------------------- settings / housekeeping
    async def update_settings(self, patch: dict) -> None:
        if patch.get("start_with_windows") is not None:
            self.autostart.set_enabled(patch["start_with_windows"])
        for k in DEFAULT_SETTINGS:
            if patch.get(k) is not None:
                self.store.settings[k] = bool(patch[k])  # mutate in place: the monitor thread reads this dict
        if not self.store.settings["previews"]:
            for e in self.history:
                if e["kind"] == "text":
                    e["preview"] = None
        self.store.save()
        await self._changed()

    async def clear_activity(self) -> None:
        self.history.clear()
        self.latest = None
        await self.conns.broadcast_phones({"type": "clip", "clip": None})
        await self._changed()

    async def check_network(self) -> None:
        ip = self.lan_ip_fn()
        if ip != self.ip:
            self.ip = ip
            self._note_address(ip)
            self.pairing.regenerate()
            self._log("network", kind="device", source=self.pc_name, detail=ip or "offline")
            await self._changed()

    def _note_address(self, ip: str | None) -> None:
        """Phones reach the PC at the address they paired with; when it changes they must scan again."""
        if ip and self.store.last_ip and ip != self.store.last_ip:
            self.address_changed_at = time.time()
        if ip and ip != self.store.last_ip:
            self.store.last_ip = ip
            self.store.save()

    async def regenerate_pairing(self) -> None:
        self.pairing.regenerate()
        await self._changed(phones=False)

    # ---------------------------------------------------------------- state
    def _log(self, event: str, clip: Clip | None = None, kind: str | None = None, source: str | None = None, status: str = "ok", detail: str | None = None) -> None:
        preview = None
        if clip and clip.kind == "text" and self.store.settings["previews"]:
            preview = " ".join(clip.text[: config.PREVIEW_CHARS * 2].split())[: config.PREVIEW_CHARS]
        elif clip and clip.kind == "image":
            preview = f"{clip.width}×{clip.height}"
        self.history.appendleft({
            "id": next(self._ids), "ts": time.time(), "event": event, "status": status, "detail": detail,
            "kind": clip.kind if clip else kind, "source": clip.source_name if clip else source,
            "size": clip.size if clip else None, "preview": preview,
        })

    async def _changed(self, save: bool = False, phones: bool = True) -> None:
        if save:
            self.store.save()
        await self.conns.broadcast_admin(self.admin_state())
        if phones:
            await self.conns.broadcast_phones({"type": "history", "history": list(self.history)})

    def hello(self, dev: Device) -> dict:
        return {
            "type": "hello", "pc_name": self.pc_name, "server_time": time.time(),
            "device": {"id": dev.id, "name": dev.name, "shortcut": bool(dev.shortcut_hash)},
            "latest": self.latest.public() if self.latest else None,
            "history": list(self.history),
            "settings": {"images": self.store.settings["images"]},
            "version": self.version_fn(),
        }

    def admin_state(self) -> dict:
        pc = self.pairing.current
        pairing = None
        if pc and pc.expires > time.time() and self.ip:
            url = f"http://{self.ip}:{self.port}/pair#{pc.code}"
            pairing = {"url": url, "qr": _qr(url), "expires_at": pc.expires, "ttl": self.pairing.ttl}
        latest = None
        if self.latest:
            latest = self.latest.public(with_text=False)
            if self.latest.kind == "text" and self.store.settings["previews"]:
                latest["preview"] = self.latest.text[: config.PREVIEW_CHARS * 2]
        return {
            "type": "state", "pc_name": self.pc_name, "server_time": time.time(),
            "network": {"ip": self.ip, "port": self.port, "online": bool(self.ip), "bind": config.BIND, "changed_at": self.address_changed_at},
            "pairing": pairing,
            "devices": [
                {"id": d.id, "name": d.name, "created": d.created, "last_seen": d.last_seen, "last_sync": d.last_sync,
                 "connected_since": self.conns.connected_since(d.id), "shortcut": bool(d.shortcut_hash)}
                for d in self.store.devices.values()
            ],
            "settings": {**self.store.settings, "start_with_windows": self.autostart.is_enabled()},
            "history": list(self.history),
            "latest": latest,
            "data_dir": str(self.store.path.parent),
            "version": self.version_fn(),
        }
