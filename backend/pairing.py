"""Single-use, expiring pairing codes, the QR matrix that carries them, and LAN address discovery."""
import secrets
import socket
import time
from dataclasses import dataclass

import qrcode


@dataclass
class PairCode:
    code: str
    expires: float
    device_id: str | None = None  # set for Home Screen hand-off codes: links a new token to an existing device


class Pairing:
    def __init__(self, ttl: float, link_ttl: float):
        self.ttl, self.link_ttl = ttl, link_ttl
        self.codes: dict[str, PairCode] = {}
        self.current: PairCode | None = None
        self.regenerate()

    def regenerate(self) -> PairCode:
        if self.current:
            self.codes.pop(self.current.code, None)
        self.current = self._issue(self.ttl)
        return self.current

    def issue_link(self, device_id: str) -> PairCode:
        return self._issue(self.link_ttl, device_id)

    def _issue(self, ttl: float, device_id: str | None = None) -> PairCode:
        now = time.time()
        self.codes = {c: p for c, p in self.codes.items() if p.expires > now}
        pc = PairCode(secrets.token_urlsafe(24), now + ttl, device_id)  # 192-bit, unguessable
        self.codes[pc.code] = pc
        return pc

    def lookup(self, code: str) -> PairCode | None:
        pc = self.codes.get(code)
        return pc if pc and pc.expires > time.time() else None

    def consume(self, code: str) -> PairCode | None:
        pc = self.lookup(code)
        if pc:
            del self.codes[code]
            if pc is self.current:
                self.current = None
        return pc

    def forget_device(self, device_id: str) -> None:
        self.codes = {c: p for c, p in self.codes.items() if p.device_id != device_id}


def qr_matrix(data: str) -> list[str]:
    # Level H (30% recovery) so the dashboard can place the logo in the middle of the code.
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_H, border=0)
    qr.add_data(data)
    qr.make(fit=True)
    return ["".join("1" if cell else "0" for cell in row) for row in qr.get_matrix()]


def lan_ip() -> str | None:
    """IPv4 address of the interface that owns the default route (normally Wi-Fi). No packet is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
        except OSError:
            return None
    return None if ip.startswith(("127.", "0.", "169.254.")) else ip
