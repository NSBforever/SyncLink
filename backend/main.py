"""FastAPI app: pages, REST API, WebSockets. Build it with create_app()."""
import asyncio
import hashlib
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from . import config, security
from .clipboard_sync import ClipboardWriteError, SyncHub
from .pairing import Pairing, lan_ip
from .store import Device, Store
from .websocket_manager import ConnectionManager

SMALL_BODY = 16 * 1024
log = logging.getLogger("synclink")


class PairIn(BaseModel):
    code: str = Field(min_length=16, max_length=64)
    name: str = Field(default="iPhone", max_length=40)


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=config.MAX_TEXT_CHARS)


class SettingsIn(BaseModel):
    auto_sync: bool | None = None
    images: bool | None = None
    previews: bool | None = None
    start_with_windows: bool | None = None


def frontend_version() -> str:
    """Fingerprint of the page files. Open pages compare it on every (re)connect and reload when it changes,
    so a phone that iOS restored from memory never keeps running an outdated page."""
    files = sorted(p for p in config.FRONTEND_DIR.glob("*") if p.suffix in (".html", ".js", ".css"))
    return hashlib.sha1(repr([(p.name, p.stat().st_mtime_ns) for p in files]).encode()).hexdigest()[:10]


def looks_like_image(b: bytes) -> bool:
    return b.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8")) or (b[:4] == b"RIFF" and b[8:12] == b"WEBP")


async def read_body(request: Request, limit: int) -> bytes:
    """Streams the body and stops at `limit`, so chunked uploads can't exhaust memory."""
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise HTTPException(413, "Payload too large")
        chunks.append(chunk)
    return b"".join(chunks)


async def parse(request: Request, model: type[BaseModel], limit: int = SMALL_BODY):
    try:
        return model.model_validate_json(await read_body(request, limit))
    except ValidationError:
        raise HTTPException(422, "Invalid request")


def create_app(*, clipboard=None, autostart=None, data_dir: Path | None = None, lan_ip_fn=None, port: int | None = None) -> FastAPI:
    port = port or config.PORT
    if clipboard is None:
        from windows.clipboard_monitor import ClipboardMonitor
        clipboard = ClipboardMonitor()
    if autostart is None:
        from windows import autostart
    store = Store(data_dir or config.DATA_DIR)
    conns = ConnectionManager()
    pairing = Pairing(config.PAIRING_TTL, config.LINK_TTL)
    hub = SyncHub(store, conns, pairing, clipboard, autostart, lan_ip_fn or (lambda: config.ADVERTISE_IP or lan_ip()), config.PC_NAME, port)
    hub.version_fn = frontend_version

    async def watch_network():
        while True:
            await asyncio.sleep(5)
            await hub.check_network()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        loop = asyncio.get_running_loop()
        clipboard.start(lambda kind, payload, seq: asyncio.run_coroutine_threadsafe(hub.from_windows(kind, payload, seq), loop), store.settings)
        task = asyncio.create_task(watch_network())
        yield
        task.cancel()
        clipboard.stop()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.hub = hub

    # ------------------------------------------------------------------ guards
    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = request.headers.get("host", "")
        is_send = request.method == "POST" and request.url.path == "/api/clip"
        reason = security.check(request.client.host if request.client else None, host, request.headers.get("origin"), request.method, config.PC_NAME)
        if reason:
            if is_send:
                log.warning("Phone send refused: %s", reason)
            return JSONResponse({"detail": reason}, status_code=403)
        length = request.headers.get("content-length")
        limit = config.MAX_BODY_BYTES if is_send else SMALL_BODY
        if length and (not length.isdigit() or int(length) > limit):
            return JSONResponse({"detail": "Payload too large"}, status_code=413)
        response = await call_next(request)
        if is_send and response.status_code >= 400:  # never the content, only that it failed and why
            log.warning("Phone send refused: HTTP %s", response.status_code)
        for k, v in security.security_headers(host).items():
            response.headers.setdefault(k, v)
        return response

    def require_admin(request: Request):
        if not security.is_admin(request.client.host if request.client else None, request.headers.get("host", "")):
            raise HTTPException(403, "The dashboard is only available on this PC")

    def require_device(request: Request) -> Device:
        dev = hub.device_for(request.cookies.get(config.COOKIE), request.headers.get("authorization"))
        if not dev:
            raise HTTPException(401, "This device is not paired")
        return dev

    def set_cookie(resp: Response, token: str):
        resp.set_cookie(config.COOKIE, token, max_age=config.COOKIE_MAX_AGE, httponly=True, samesite="strict", path="/")

    # ------------------------------------------------------------------ pages
    page = lambda name: FileResponse(config.FRONTEND_DIR / name, headers={"Cache-Control": "no-store"})

    @app.get("/", include_in_schema=False)
    @app.get("/pair", include_in_schema=False)
    async def phone_page():
        return page("phone.html")

    @app.get("/desktop", include_in_schema=False, dependencies=[Depends(require_admin)])
    async def desktop_page():
        return page("desktop.html")

    app.mount("/static", StaticFiles(directory=config.FRONTEND_DIR), name="static")

    # ------------------------------------------------------------------ pairing (unauthenticated, code-gated)
    @app.post("/api/pair/info")
    async def pair_info(request: Request):
        body = await parse(request, PairIn)
        pc = hub.pairing.lookup(body.code)
        if not pc:
            raise HTTPException(410, "This pairing code has expired or was already used")
        linked = store.devices.get(pc.device_id) if pc.device_id else None
        return {"pc_name": config.PC_NAME, "expires_at": pc.expires, "link_device": linked.name if linked else None}

    @app.post("/api/pair/confirm")
    async def pair_confirm(request: Request):
        body = await parse(request, PairIn)
        result = await hub.pair(body.code, body.name.strip() or "iPhone")
        if not result:
            raise HTTPException(410, "This pairing code has expired or was already used")
        dev, token = result
        resp = JSONResponse({"device": {"id": dev.id, "name": dev.name}, "pc_name": config.PC_NAME})
        set_cookie(resp, token)
        return resp

    # ------------------------------------------------------------------ device API
    @app.get("/api/me")
    async def me(request: Request, dev: Device = Depends(require_device)):
        resp = JSONResponse(hub.hello(dev))
        if token := request.cookies.get(config.COOKIE):
            set_cookie(resp, token)  # slide the expiry forward on every visit
        return resp

    @app.post("/api/device/disconnect")
    async def device_disconnect(dev: Device = Depends(require_device)):
        await hub.revoke(dev.id)
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(config.COOKIE, path="/")
        return resp

    @app.post("/api/device/link")
    async def device_link(dev: Device = Depends(require_device)):
        pc = hub.pairing.issue_link(dev.id)
        return {"code": pc.code, "expires_at": pc.expires}

    @app.post("/api/device/shortcut")
    async def device_shortcut(request: Request, dev: Device = Depends(require_device)):
        if request.headers.get("authorization"):
            raise HTTPException(403, "Create Shortcut keys from the SyncLink page")
        token = hub.new_shortcut_token(dev)
        return {"token": token, "base": f"http://{request.headers.get('host')}"}

    @app.post("/api/clip")
    async def post_clip(request: Request, dev: Device = Depends(require_device)):
        ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
        body = await read_body(request, config.MAX_BODY_BYTES)
        try:
            if ctype == "application/json":
                kind, payload = "text", TextIn.model_validate_json(body).text
            elif ctype.startswith("image/"):
                kind, payload = "image", body
            elif ctype.startswith("text/"):
                kind, payload = "text", body.decode("utf-8")
            elif ctype in ("", "application/octet-stream"):  # Shortcuts "File" bodies may be untyped
                kind, payload = ("image", body) if looks_like_image(body) else ("text", body.decode("utf-8"))
            else:
                raise HTTPException(415, "Send JSON {\"text\": ...}, text/plain or an image")
            return await hub.from_device(dev, kind, payload)
        except (ValidationError, UnicodeDecodeError):
            raise HTTPException(422, "Invalid text payload")
        except ValueError as e:  # raised by the hub with user-safe messages
            raise HTTPException(400, str(e))
        except ClipboardWriteError:
            raise HTTPException(503, "The Windows clipboard is busy. Try again.")

    @app.get("/api/clip/{clip_id}")  # registered second (decorators apply bottom-up), so /latest wins
    @app.get("/api/clip/latest")
    async def get_clip(clip_id: int | None = None, dev: Device = Depends(require_device)):
        clip = hub.clip_for(dev, clip_id)
        if not clip:
            return Response(status_code=204 if clip_id is None else 404)
        if clip.kind == "text":
            return Response(clip.text, media_type="text/plain; charset=utf-8")
        return Response(clip.data, media_type=clip.mime)

    # ------------------------------------------------------------------ dashboard API (this PC only)
    admin = [Depends(require_admin)]

    @app.get("/api/admin/state", dependencies=admin)
    async def admin_state():
        return hub.admin_state()

    @app.post("/api/admin/pairing", dependencies=admin)
    async def admin_pairing():
        await hub.regenerate_pairing()
        return {"ok": True}

    @app.post("/api/admin/devices/{device_id}/revoke", dependencies=admin)
    async def admin_revoke(device_id: str):
        if not await hub.revoke(device_id):
            raise HTTPException(404, "Unknown device")
        return {"ok": True}

    @app.post("/api/admin/devices/revoke-all", dependencies=admin)
    async def admin_revoke_all():
        await hub.revoke_all()
        return {"ok": True}

    @app.post("/api/admin/settings", dependencies=admin)
    async def admin_settings(request: Request):
        body = await parse(request, SettingsIn)
        try:
            await hub.update_settings(body.model_dump())
        except OSError:
            raise HTTPException(500, "Could not change the Windows startup entry")
        return {"ok": True}

    @app.post("/api/admin/history/clear", dependencies=admin)
    async def admin_clear():
        await hub.clear_activity()
        return {"ok": True}

    @app.post("/api/admin/push", dependencies=admin)
    async def admin_push():
        content = await clipboard.read_now()
        if not content:
            raise HTTPException(404, "The Windows clipboard has no text or image")
        return {"status": await hub.from_windows(*content)}

    # ------------------------------------------------------------------ WebSockets
    def ws_rejected(ws: WebSocket) -> bool:
        return bool(security.check(ws.client.host if ws.client else None, ws.headers.get("host", ""), ws.headers.get("origin"), "WS", config.PC_NAME))

    @app.websocket("/ws")
    async def ws_phone(ws: WebSocket):
        if ws_rejected(ws):
            return await ws.close(code=1008)
        dev = hub.device_for(ws.cookies.get(config.COOKIE), None)
        await ws.accept()
        if not dev:
            return await ws.close(code=4001)
        try:
            await hub.phone_connected(dev, ws)
            while True:  # phones only listen, apart from heartbeat pings
                if await ws.receive_text() == "ping":
                    await ws.send_json({"type": "pong"})
        except WebSocketDisconnect:
            pass
        finally:
            await hub.phone_disconnected(dev, ws)

    @app.websocket("/ws/admin")
    async def ws_admin(ws: WebSocket):
        if ws_rejected(ws) or not security.is_admin(ws.client.host if ws.client else None, ws.headers.get("host", "")):
            return await ws.close(code=1008)
        await ws.accept()
        conns.admins.add(ws)
        try:
            await ws.send_json(hub.admin_state())
            while True:
                if await ws.receive_text() == "ping":
                    await ws.send_json({"type": "pong"})
        except WebSocketDisconnect:
            pass
        finally:
            conns.admins.discard(ws)

    return app
