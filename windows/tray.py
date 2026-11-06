"""System-tray icon: live engine status plus Start / Stop / Restart / Exit. No window needed."""
import logging
import math
import threading

from PIL import Image, ImageChops, ImageDraw, ImageFilter

log = logging.getLogger("synclink")

INK, WHITE, BLUE, GREY = (16, 20, 38, 255), (255, 255, 255, 255), (56, 189, 248, 255), (140, 150, 165, 255)
LAV, PINK = (167, 139, 250, 255), (219, 39, 119, 255)
STATES = {  # state -> (status-dot colour, label)
    "connected": (BLUE, "Connected"),
    "running": (GREY, "Running"),
    "disconnected": (GREY, "Disconnected"),
    "reconnecting": (LAV, "Reconnecting"),
    "error": (PINK, "Error"),
    "stopped": (None, "Stopped"),
}
WM_QUERYENDSESSION, WM_ENDSESSION = 0x0011, 0x0016

# The mark: two halves that nest into one shape, the PC and the iPhone sharing one clipboard. Each half
# is a thick round-capped arc; the second is the first turned 180° about the centre. Unit-square values.
OFFSET, RADIUS, START, SWEEP, STROKE, TILE_RADIUS = 0.101, 0.201, 120, 150, 0.201, 0.23


def _halves(s: int) -> list[tuple[float, float, float]]:
    return [(0.5 - OFFSET, 0.5 - OFFSET, START), (0.5 + OFFSET, 0.5 + OFFSET, START + 180)]


def _mask(s: int) -> Image.Image:
    m = Image.new("L", (s, s), 0)
    d = ImageDraw.Draw(m)
    for cx, cy, a in _halves(s):
        d.arc([(cx - RADIUS) * s, (cy - RADIUS) * s, (cx + RADIUS) * s, (cy + RADIUS) * s], a, a + SWEEP, fill=255, width=int(STROKE * s))
        for t in (a, a + SWEEP):  # round caps
            x = cx + (RADIUS - STROKE / 2) * math.cos(math.radians(t))
            y = cy + (RADIUS - STROKE / 2) * math.sin(math.radians(t))
            d.ellipse([(x - STROKE / 2) * s, (y - STROKE / 2) * s, (x + STROKE / 2) * s, (y + STROKE / 2) * s], fill=255)
    return m


def icon_image(size: int = 64, dot=None, dim: bool = False, trail: bool = False) -> Image.Image:
    """The mark on a white tile, an optional status dot, and (for large icons) the blue spin trail."""
    s = max(size * 4, 512)
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * TILE_RADIUS), fill=WHITE)
    m = _mask(s)
    if trail:  # copies turned backwards about the centre, fading: the two halves spinning in sync
        acc = Image.new("L", (s, s), 0)
        for i in range(1, 15):
            rot = m.rotate(-i * 1.6, resample=Image.BICUBIC, center=(s / 2, s / 2))
            acc = ImageChops.lighter(acc, rot.point(lambda p, k=i: int(p * (1 - k / 15) ** 1.6)))
        acc = acc.filter(ImageFilter.GaussianBlur(s * 0.012)).point(lambda p: int(p * 0.85))
        img.paste(Image.new("RGBA", (s, s), BLUE), (0, 0), acc)
    img.paste(Image.new("RGBA", (s, s), GREY if dim else INK), (0, 0), m)
    if dot:
        r2 = s * 0.16
        d = ImageDraw.Draw(img)
        d.ellipse([s - 2 * r2 - 2, s - 2 * r2 - 2, s - 2, s - 2], fill=dot, outline=WHITE, width=int(s * 0.05))
    return img.resize((size, size), Image.LANCZOS)


def mark_svg() -> str:
    """The same geometry as a vector mark (no tile) that takes its colour from CSS."""
    paths = []
    rc = RADIUS - STROKE / 2  # Pillow strokes inward from the radius; SVG strokes on the centre line
    for cx, cy, a in _halves(1):
        x0, y0 = cx + rc * math.cos(math.radians(a)), cy + rc * math.sin(math.radians(a))
        x1, y1 = cx + rc * math.cos(math.radians(a + SWEEP)), cy + rc * math.sin(math.radians(a + SWEEP))
        paths.append(f"M{x0 * 100:.2f} {y0 * 100:.2f}A{rc * 100:.2f} {rc * 100:.2f} 0 0 1 {x1 * 100:.2f} {y1 * 100:.2f}")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" fill="none" stroke="currentColor" '
            f'stroke-width="{STROKE * 100:.2f}" stroke-linecap="round"><path d="{" ".join(paths)}"/></svg>\n')


class Tray:
    def __init__(self, engine, open_dashboard):
        import pystray
        from windows import autostart

        self.engine, self.autostart = engine, autostart
        self.state, self.detail = "reconnecting", "Starting"
        bg = lambda fn: (lambda *_: threading.Thread(target=fn, daemon=True).start())  # keep the menu responsive
        M = pystray.MenuItem
        self.icon = pystray.Icon("SyncLink", icon_image(), "SyncLink: starting", menu=pystray.Menu(
            M(lambda _: f"{STATES[self.state][1]}: {self.detail}", None, enabled=False),
            pystray.Menu.SEPARATOR,
            M("Open dashboard", lambda *_: open_dashboard(), default=True, enabled=lambda _: engine.alive()),
            pystray.Menu.SEPARATOR,
            M("Start sync", bg(engine.start), enabled=lambda _: not engine.wanted or bool(engine.error)),
            M("Stop sync", bg(engine.stop), enabled=lambda _: engine.wanted),
            M("Restart sync", bg(engine.restart)),
            pystray.Menu.SEPARATOR,
            M("Start with Windows", self._toggle_autostart, checked=lambda _: autostart.is_enabled()),
            pystray.Menu.SEPARATOR,
            M("Exit SyncLink", lambda icon, _: icon.stop()),
        ))
        # pystray answers unhandled messages with 0, and 0 to WM_QUERYENDSESSION means "block sign-out
        # / shutdown". Allow it, and stop cleanly when Windows ends the session.
        handlers = getattr(self.icon, "_message_handlers", None)
        if handlers is not None:
            handlers[WM_QUERYENDSESSION] = lambda w, l: 1
            handlers[WM_ENDSESSION] = self._end_session

    def _toggle_autostart(self, icon, _item):
        try:
            self.autostart.set_enabled(not self.autostart.is_enabled())
        except OSError:
            log.exception("Could not change the startup entry")
        icon.update_menu()

    def _end_session(self, ending, _lparam):
        if ending:
            log.info("Windows is ending the session; stopping SyncLink")
            self.engine.stop()
            self.icon.stop()
        return 0

    def show(self, state: str, detail: str) -> None:
        self.state, self.detail = state, detail
        dot, label = STATES[state]
        self.icon.icon = icon_image(64, dot, dim=state == "stopped")
        self.icon.title = f"SyncLink: {label}. {detail}"[:127]
        self.icon.update_menu()

    def run(self) -> None:
        self.icon.run()


if __name__ == "__main__":  # regenerate the web icons: python -m windows.tray
    from pathlib import Path
    out = Path(__file__).resolve().parent.parent / "frontend"
    icon_image(180, trail=True).save(out / "icon-180.png")   # iPhone Home Screen
    icon_image(512, trail=True).save(out / "icon-512.png")   # store listings, the README, a website
    icon_image(64).save(out / "favicon.png")
    (out / "mark.svg").write_text(mark_svg(), "utf-8")
