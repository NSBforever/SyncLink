import threading

from conftest import LAN, WS, pair, png


def test_windows_copy_reaches_phone(pc, phone, clip):  # TEST 1 (engine level)
    pair(pc, phone)
    with phone.websocket_connect(WS, headers={"origin": LAN}) as ws:
        assert ws.receive_json()["type"] == "hello"
        assert clip.copy("text", "hello from windows") == "ok"
        msg = ws.receive_json()
        assert msg["type"] == "clip" and msg["clip"]["text"] == "hello from windows" and msg["clip"]["source"] == "windows"
    assert phone.get("/api/clip/latest").text == "hello from windows"
    dev = pc.get("/api/admin/state").json()["devices"][0]
    assert dev["last_sync"]


def test_phone_text_lands_on_windows(pc, phone, make, clip):  # TEST 2 (engine level)
    pair(pc, phone)
    other = make(ip="192.168.1.21")
    pair(pc, other, name="Second iPhone")
    with other.websocket_connect(WS, headers={"origin": LAN}) as ws:
        ws.receive_json()
        r = phone.post("/api/clip", json={"text": "from the phone ✨"})
        assert r.json()["status"] == "ok"
        assert clip.writes[-1] == ("text", "from the phone ✨")
        while (m := ws.receive_json())["type"] != "clip":
            pass
        assert m["clip"]["text"] == "from the phone ✨"


def test_duplicates_are_not_resent(pc, phone, clip):  # TEST 4
    pair(pc, phone)
    assert clip.copy("text", "same") == "ok"
    assert clip.copy("text", "same") == "duplicate"
    hist = [e for e in pc.get("/api/admin/state").json()["history"] if e["event"] == "from_pc"]
    assert len(hist) == 1
    # Phone re-sending what's already shared still (re)writes Windows, but isn't re-broadcast.
    assert phone.post("/api/clip", json={"text": "same"}).json()["status"] == "duplicate"
    assert clip.writes[-1] == ("text", "same")


def test_stale_windows_change_never_overwrites_newer(pc, phone, clip):  # loop + ordering guard
    pair(pc, phone)
    phone.post("/api/clip", json={"text": "newest from phone"})
    assert clip.copy("text", "older windows copy", seq=0) == "superseded"
    assert phone.get("/api/clip/latest").text == "newest from phone"


def test_long_text(pc, phone, clip):  # TEST 9
    pair(pc, phone)
    long_text = ("SyncLink long text ✓ " * 50_000)[:1_000_000]
    assert phone.post("/api/clip", content=long_text.encode(), headers={"content-type": "text/plain; charset=utf-8"}).json()["status"] == "ok"
    assert clip.writes[-1][1] == long_text
    assert clip.copy("text", long_text[::-1]) == "ok"
    assert phone.get("/api/clip/latest").text == long_text[::-1]


def test_close_together_updates_resolve_predictably(pc, make, clip):  # TEST 10
    phones = [make(ip=f"192.168.1.{30 + i}") for i in range(4)]
    for i, p in enumerate(phones):
        pair(pc, p, name=f"Phone {i}")
    results = []

    def fire(i, p):
        results.append(p.post("/api/clip", json={"text": f"burst {i}"}).json()["status"])
        clip.copy("text", f"windows {i}")

    threads = [threading.Thread(target=fire, args=(i, p)) for i, p in enumerate(phones)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == ["ok"] * 4
    # Whatever the interleaving, the shared slot equals the real Windows clipboard.
    shared = phones[0].get("/api/clip/latest").text
    assert shared == clip.content[1]


def test_images_both_ways(pc, phone, clip):  # TEST 11
    pair(pc, phone)
    img = png()
    r = phone.post("/api/clip", content=img, headers={"content-type": "image/png"})
    assert r.json()["status"] == "ok"
    assert clip.writes[-1] == ("image", img)
    got = phone.get(f"/api/clip/{r.json()['id']}")
    assert got.headers["content-type"] == "image/png" and got.content == img
    assert clip.copy("image", png((167, 139, 250))) == "ok"
    assert clip.copy("image", png((167, 139, 250))) == "duplicate"  # pixel-hash dedupe
    assert phone.post("/api/clip", content=b"\x89PNG not really", headers={"content-type": "image/png"}).status_code == 400
    pc.post("/api/admin/settings", json={"images": False})
    assert phone.post("/api/clip", content=img, headers={"content-type": "image/png"}).status_code == 400
    assert clip.copy("image", png((1, 2, 3))) == "ignored"


def test_untyped_shortcut_bodies(pc, phone, clip):
    pair(pc, phone)
    phone.post("/api/clip", content="plain words".encode(), headers={"content-type": "application/octet-stream"})
    assert clip.writes[-1] == ("text", "plain words")
    phone.post("/api/clip", content=png(), headers={"content-type": ""})
    assert clip.writes[-1][0] == "image"


def test_sensitive_copy_is_skipped(pc, phone, clip):
    pair(pc, phone)
    assert clip.copy("skipped", "sensitive") == "skipped"
    assert phone.get("/api/clip/latest").status_code == 204
    assert pc.get("/api/admin/state").json()["history"][0]["detail"] == "sensitive"


def test_privacy_controls(pc, phone, clip):
    pair(pc, phone)
    clip.copy("text", "private note")
    assert pc.get("/api/admin/state").json()["history"][0]["preview"] == "private note"
    pc.post("/api/admin/settings", json={"previews": False})
    state = pc.get("/api/admin/state").json()
    assert all(e["preview"] is None for e in state["history"] if e["kind"] == "text")
    assert "preview" not in state["latest"]
    pc.post("/api/admin/history/clear")
    assert pc.get("/api/admin/state").json()["history"] == []
    assert phone.get("/api/clip/latest").status_code == 204


def test_auto_sync_off_and_manual_push(pc, phone, clip):
    pair(pc, phone)
    pc.post("/api/admin/settings", json={"auto_sync": False, "start_with_windows": True})
    s = pc.get("/api/admin/state").json()["settings"]
    assert s["auto_sync"] is False and s["start_with_windows"] is True
    assert clip.settings["auto_sync"] is False  # the monitor thread reads this same dict
    clip.content = ("text", "pushed by hand")
    assert pc.post("/api/admin/push").json()["status"] == "ok"
    assert phone.get("/api/clip/latest").text == "pushed by hand"


def test_windows_clipboard_busy(pc, phone, clip):
    pair(pc, phone)
    clip.fail = True
    r = phone.post("/api/clip", json={"text": "won't fit"})
    assert r.status_code == 503
    assert pc.get("/api/admin/state").json()["history"][0]["status"] == "failed"
