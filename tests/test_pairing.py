import time

from fastapi.testclient import TestClient

from backend.main import create_app
from conftest import LAN, PC_IP, PHONE_IP, WS, FakeAutostart, FakeClipboard, pair


def test_qr_carries_lan_url_and_secret_in_fragment(pc):
    p = pc.get("/api/admin/state").json()["pairing"]
    assert p["url"].startswith(f"http://{PC_IP}:8765/pair#")  # fragment: never sent to the server or logged
    assert len(p["url"].split("#")[1]) >= 32
    assert all(set(row) <= {"0", "1"} for row in p["qr"]) and len(p["qr"]) == len(p["qr"][0]) >= 21


def test_pair_flow(pc, phone):
    code = pc.get("/api/admin/state").json()["pairing"]["url"].split("#")[1]
    info = phone.post("/api/pair/info", json={"code": code}).json()
    assert info["pc_name"] and info["link_device"] is None
    r = phone.post("/api/pair/confirm", json={"code": code, "name": "Sai's iPhone"})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    me = phone.get("/api/me").json()
    assert me["device"]["name"] == "Sai's iPhone"
    state = pc.get("/api/admin/state").json()
    assert [d["name"] for d in state["devices"]] == ["Sai's iPhone"]
    assert state["history"][0]["event"] == "paired"


def test_code_is_single_use(pc, phone, make):
    code = pc.get("/api/admin/state").json()["pairing"]["url"].split("#")[1]
    assert phone.post("/api/pair/confirm", json={"code": code}).status_code == 200
    intruder = make(ip="192.168.1.66")
    assert intruder.post("/api/pair/confirm", json={"code": code}).status_code == 410


def test_expired_code_rejected(app, pc, phone):  # TEST 7
    code = pc.get("/api/admin/state").json()["pairing"]["url"].split("#")[1]
    app.state.hub.pairing.current.expires = time.time() - 1
    assert phone.post("/api/pair/info", json={"code": code}).status_code == 410
    assert phone.post("/api/pair/confirm", json={"code": code}).status_code == 410
    assert pc.get("/api/admin/state").json()["pairing"] is None  # dashboard shows "expired"
    assert pc.post("/api/admin/pairing").status_code == 200
    assert pc.get("/api/admin/state").json()["pairing"]["url"].split("#")[1] != code


def test_regenerate_invalidates_old_code(pc, phone):
    old = pc.get("/api/admin/state").json()["pairing"]["url"].split("#")[1]
    pc.post("/api/admin/pairing")
    assert phone.post("/api/pair/confirm", json={"code": old}).status_code == 410


def test_wifi_change_moves_the_qr_code(app, pc):  # TEST 5 (server side)
    old = pc.get("/api/admin/state").json()["pairing"]["url"]
    hub = app.state.hub
    hub.lan_ip_fn = lambda: None  # Wi-Fi dropped
    pc.portal.call(hub.check_network)
    s = pc.get("/api/admin/state").json()
    assert s["network"]["online"] is False and s["pairing"] is None
    hub.lan_ip_fn = lambda: "10.0.0.7"  # joined another network
    pc.portal.call(hub.check_network)
    s = pc.get("/api/admin/state").json()
    assert s["pairing"]["url"].startswith("http://10.0.0.7:8765/pair#") and s["pairing"]["url"] != old
    assert [e["detail"] for e in s["history"] if e["event"] == "network"] == ["10.0.0.7", "offline"]
    assert s["network"]["changed_at"]  # the dashboard tells phones to scan again
    assert hub.store.last_ip == "10.0.0.7"  # remembered across restarts


def test_unpaired_device_is_refused(phone):
    assert phone.get("/api/me").status_code == 401
    assert phone.post("/api/clip", json={"text": "x"}).status_code == 401
    assert phone.get("/api/clip/latest").status_code == 401


def test_pairing_survives_restart_and_refresh(tmp_path, pc, phone):  # TEST 6 (server side)
    pair(pc, phone)
    assert phone.get("/api/me").status_code == 200  # a Safari refresh just re-sends the cookie
    restarted = create_app(clipboard=FakeClipboard(), autostart=FakeAutostart(), data_dir=tmp_path, lan_ip_fn=lambda: PC_IP, port=8765)
    with TestClient(restarted, base_url=LAN, client=(PHONE_IP, 50000), cookies=dict(phone.cookies)) as again:
        assert again.get("/api/me").status_code == 200


def test_home_screen_link_reuses_device(pc, phone, make):
    dev_id = pair(pc, phone)
    code = phone.post("/api/device/link").json()["code"]
    home_app = make()  # separate cookie jar, like an iOS Home Screen web app
    assert home_app.post("/api/pair/info", json={"code": code}).json()["link_device"] == "iPhone"
    assert home_app.post("/api/pair/confirm", json={"code": code}).json()["device"]["id"] == dev_id
    assert home_app.get("/api/me").status_code == 200 and phone.get("/api/me").status_code == 200
    assert len(pc.get("/api/admin/state").json()["devices"]) == 1


def test_revoke_from_pc_kicks_live_phone(pc, phone):
    dev_id = pair(pc, phone)
    with phone.websocket_connect(WS, headers={"origin": LAN}) as ws:
        assert ws.receive_json()["type"] == "hello"
        assert pc.get("/api/admin/state").json()["devices"][0]["connected_since"]
        assert pc.post(f"/api/admin/devices/{dev_id}/revoke").status_code == 200
        assert ws.receive_json()["type"] == "revoked"
    assert phone.get("/api/me").status_code == 401


def test_phone_can_disconnect_itself(pc, phone):
    pair(pc, phone)
    assert phone.post("/api/device/disconnect").status_code == 200
    assert phone.get("/api/me").status_code == 401
    assert pc.get("/api/admin/state").json()["devices"] == []
