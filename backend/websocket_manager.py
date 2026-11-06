"""Tracks live WebSocket connections: phones (per device) and dashboards."""
import time

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self):
        self.phones: dict[str, dict[WebSocket, float]] = {}  # device id -> {socket: connected_at}
        self.admins: set[WebSocket] = set()

    def add_phone(self, device_id: str, ws: WebSocket) -> bool:
        """Returns True if this is the device's first live socket."""
        socks = self.phones.setdefault(device_id, {})
        socks[ws] = time.time()
        return len(socks) == 1

    def remove_phone(self, device_id: str, ws: WebSocket) -> None:
        socks = self.phones.get(device_id, {})
        socks.pop(ws, None)
        if not socks:
            self.phones.pop(device_id, None)

    def connected_since(self, device_id: str) -> float | None:
        socks = self.phones.get(device_id)
        return min(socks.values()) if socks else None

    async def _send(self, ws: WebSocket, msg: dict) -> bool:
        try:
            await ws.send_json(msg)
            return True
        except Exception:  # socket died mid-send; its receive loop cleans it up
            return False

    async def send_phone(self, device_id: str, msg: dict) -> bool:
        results = [await self._send(ws, msg) for ws in list(self.phones.get(device_id, {}))]
        return any(results)

    async def broadcast_phones(self, msg: dict) -> list[str]:
        """Returns ids of devices that received the message."""
        return [d for d in list(self.phones) if await self.send_phone(d, msg)]

    async def broadcast_admin(self, msg: dict) -> None:
        for ws in list(self.admins):
            if not await self._send(ws, msg):
                self.admins.discard(ws)

    async def close_device(self, device_id: str, code: int = 4001) -> None:
        for ws in list(self.phones.pop(device_id, {})):
            await self._send(ws, {"type": "revoked"})
            try:
                await ws.close(code=code)
            except Exception:
                pass
