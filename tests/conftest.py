import io
import itertools
import threading

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.main import create_app

PC_IP = "192.168.1.50"
PHONE_IP = "192.168.1.20"
LAN = f"http://{PC_IP}:8765"
LOCAL = "http://127.0.0.1:8765"
WS = f"ws://{PC_IP}:8765/ws"


class FakeClipboard:
    """Stands in for the Windows monitor; drives the exact same callback path."""

    def __init__(self):
        self.seq = itertools.count(1)
        self.writes: list = []
        self.content = None
        self.fail = False
        self.lock = threading.Lock()

    def start(self, on_change, settings):
        self.on_change, self.settings = on_change, settings

    def stop(self):
        pass

    def copy(self, kind, payload, seq=None):
        """Simulates the user copying on Windows; returns the hub's verdict."""
        if seq is None:
            with self.lock:  # like the real clipboard: content and sequence number change together
                self.content = (kind, payload)
                seq = next(self.seq)
        return self.on_change(kind, payload, seq).result(timeout=5)

    async def write(self, kind, payload):
        if self.fail:
            raise OSError("clipboard busy")
        with self.lock:
            self.writes.append((kind, payload))
            self.content = (kind, payload)
            return next(self.seq)

    async def read_now(self):
        return (*self.content, next(self.seq)) if self.content else None


class FakeAutostart:
    def __init__(self):
        self.enabled = False

    def is_enabled(self):
        return self.enabled

    def set_enabled(self, on):
        self.enabled = on


@pytest.fixture
def clip():
    return FakeClipboard()


@pytest.fixture
def app(tmp_path, clip):
    return create_app(clipboard=clip, autostart=FakeAutostart(), data_dir=tmp_path, lan_ip_fn=lambda: PC_IP, port=8765)


@pytest.fixture
def pc(app):
    """The dashboard browser on the PC itself. Entering it runs the app lifespan."""
    with TestClient(app, base_url=LOCAL, client=("127.0.0.1", 50001), headers={"origin": LOCAL}) as c:
        yield c


@pytest.fixture
def make(app, pc):
    """Factory for extra clients (phones, attackers) sharing the app's event loop."""
    def _make(ip=PHONE_IP, base=LAN, origin=True):
        c = TestClient(app, base_url=base, client=(ip, 50000), headers={"origin": base} if origin else {})
        c.portal = pc.portal
        return c
    return _make


@pytest.fixture
def phone(make):
    return make()


def pair(pc, phone, name="iPhone"):
    if not pc.get("/api/admin/state").json()["pairing"]:  # codes are single-use: "Pair another device"
        pc.post("/api/admin/pairing")
    code = pc.get("/api/admin/state").json()["pairing"]["url"].split("#", 1)[1]
    r = phone.post("/api/pair/confirm", json={"code": code, "name": name})
    assert r.status_code == 200, r.text
    return r.json()["device"]["id"]


def png(color=(56, 189, 248), size=(32, 24)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()
