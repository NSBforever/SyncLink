import logging

import pytest
from starlette.websockets import WebSocketDisconnect

from backend import config
from conftest import LAN, LOCAL, PC_IP, WS, pair


def test_public_internet_clients_refused(make):  # TEST 8
    stranger = make(ip="8.8.8.8")
    assert stranger.get("/").status_code == 403
    assert stranger.post("/api/pair/info", json={"code": "x" * 32}).status_code == 403


def test_dns_rebinding_host_refused(make):
    evil = make(base="http://evil.example:8765")
    assert evil.get("/api/me").status_code == 403


def test_cross_site_post_refused(pc, make):  # CSRF: another website POSTing into SyncLink
    phone = make()
    pair(pc, phone)
    phone.headers["origin"] = "http://evil.example"
    assert phone.post("/api/clip", json={"text": "injected"}).status_code == 403
    pc.headers["origin"] = "http://evil.example"
    assert pc.post("/api/admin/devices/revoke-all").status_code == 403


def test_dashboard_only_on_this_pc(make):
    lan_peer = make()  # another machine on the Wi-Fi
    assert lan_peer.get("/desktop").status_code == 403
    assert lan_peer.get("/api/admin/state").status_code == 403
    sneaky = make(ip="127.0.0.1", base=LAN)  # local, but addressed by LAN IP (rebinding-style)
    assert sneaky.get("/api/admin/state").status_code == 403


def test_guessed_and_malformed_codes(phone):
    assert phone.post("/api/pair/confirm", json={"code": "A" * 32}).status_code == 410
    assert phone.post("/api/pair/confirm", json={"code": "short"}).status_code == 422
    assert phone.post("/api/pair/info", content=b"not json", headers={"content-type": "application/json"}).status_code == 422


def test_payload_limits(pc, phone):
    pair(pc, phone)
    big = phone.post("/api/clip", content=b"x" * (config.MAX_BODY_BYTES + 1), headers={"content-type": "text/plain"})
    assert big.status_code == 413
    assert phone.post("/api/pair/info", content=b"{" + b" " * 70_000 + b"}", headers={"content-type": "application/json"}).status_code == 413
    too_long = phone.post("/api/clip", content=("y" * (config.MAX_TEXT_CHARS + 1)).encode(), headers={"content-type": "text/plain"})
    assert too_long.status_code == 400


def test_shortcut_bearer_token(pc, phone, make):
    pair(pc, phone)
    token = phone.post("/api/device/shortcut").json()["token"]
    shortcut = make(origin=False)  # Apple Shortcuts: no cookies, no Origin
    auth = {"authorization": f"Bearer {token}"}
    assert shortcut.post("/api/clip", content="from shortcut".encode(), headers={**auth, "content-type": "text/plain"}).json()["status"] == "ok"
    assert shortcut.get("/api/clip/latest", headers=auth).text == "from shortcut"
    assert shortcut.get("/api/clip/latest", headers={"authorization": "Bearer wrong"}).status_code == 401
    assert shortcut.post("/api/device/shortcut", headers=auth).status_code == 403  # can't mint keys with a key
    new = phone.post("/api/device/shortcut").json()["token"]  # rotating revokes the old key
    assert shortcut.get("/api/clip/latest", headers=auth).status_code == 401
    assert shortcut.get("/api/clip/latest", headers={"authorization": f"Bearer {new}"}).status_code == 200


def test_websocket_guards(pc, make):
    stranger = make()
    with stranger.websocket_connect(WS, headers={"origin": LAN}) as ws:  # not paired
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == 4001
    phone = make()
    pair(pc, phone)
    with pytest.raises(WebSocketDisconnect):  # cross-site WebSocket hijack attempt
        with phone.websocket_connect(WS, headers={"origin": "http://evil.example"}) as ws:
            ws.receive_json()
    with pytest.raises(WebSocketDisconnect):  # dashboard socket from the LAN
        with phone.websocket_connect(f"ws://{PC_IP}:8765/ws/admin", headers={"origin": LAN}) as ws:
            ws.receive_json()
    with pc.websocket_connect("ws://127.0.0.1:8765/ws/admin", headers={"origin": LOCAL}) as ws:
        assert ws.receive_json()["type"] == "state"


def test_security_headers(phone):
    h = phone.get("/").headers
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["x-frame-options"] == "DENY" and h["cache-control"] == "no-store" and h["referrer-policy"] == "no-referrer"


def test_clipboard_content_never_logged_or_stored(pc, phone, clip, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    pair(pc, phone)
    secret = "hunter2-SECRET-clipboard-value"
    phone.post("/api/clip", json={"text": secret})
    clip.copy("text", secret + "-from-windows")
    clip.fail = True
    phone.post("/api/clip", json={"text": secret + "-fail"})
    assert secret not in caplog.text
    stored = (tmp_path / "state.json").read_text()
    assert secret not in stored
    assert phone.cookies.get(config.COOKIE) not in stored  # only token hashes are persisted
