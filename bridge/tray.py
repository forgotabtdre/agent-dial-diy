"""Tray icon and menu. Everything it does is handed to the bridge's own loop."""
import ctypes
import threading

import pystray
from PIL import Image, ImageDraw
from pystray import Menu, MenuItem as Item

COLOURS = {"b": "#FFA51F", "w": "#3B9EFF", "d": "#35D07F", "i": "#9AA5B1", "": "#4A525C"}
LABELS = {"b": "needs you", "w": "working", "d": "done"}
WM_LBUTTONUP, WM_RBUTTONUP, WM_NOTIFY = 0x0202, 0x0205, 0x0400 + 11     # the last is pystray's own


def picture(status, size=64):
    big = Image.new("RGBA", (size * 4, size * 4))
    draw, u = ImageDraw.Draw(big), size * 4 / 64
    draw.ellipse([2 * u, 2 * u, 62 * u, 62 * u], fill=COLOURS[status])
    draw.ellipse([13 * u, 13 * u, 51 * u, 51 * u], fill="#15191E")
    draw.ellipse([27 * u, 17 * u, 37 * u, 27 * u], fill="white")
    return big.resize((size, size), Image.LANCZOS)


def sure(name):
    """Ask on this PC before an agent may act unasked. No is the default."""
    text = (f"Let {name} run commands and edit files without asking?\n\n"
            "Risky requests still come to you. It ends when Agent Dial restarts.")
    # Yes and No, a warning sign, No chosen, in front of other windows
    return ctypes.windll.user32.MessageBoxW(None, text, "Auto-approve", 0x4 | 0x30 | 0x100 | 0x10000 | 0x40000) == 6


class _Icon(pystray.Icon):
    def _on_notify(self, wparam, lparam):
        if lparam in (WM_LBUTTONUP, WM_RBUTTONUP):      # either button; always up to date
            self.update_menu()
            super()._on_notify(wparam, WM_RBUTTONUP)


class Tray:
    def __init__(self, app, pages):
        self.app, self.pages = app, pages
        self.shown = None
        self.icon = _Icon("agent-dial", picture(""), "Agent Dial", Menu(self.items))

    def start(self):
        self.icon.run_detached()

    def stop(self):
        self.icon.stop()

    def refresh(self):
        """Called often from the bridge's loop; touches the icon only on a change."""
        now = (self.app.link.kind if self.app.link else "",
               tuple(a["status"] for _, a in self.app.entries()[:-1]))
        if now != self.shown:
            self.shown = now
            self.icon.icon = picture(next((s for s in "bwd" if s in now[1]), "i") if now[0] else "")
            self.icon.title = self.summary()[:120]

    def summary(self):
        link, states = self.shown or ("", ())
        counts = [f"{states.count(s)} {LABELS[s]}" for s in "bwd" if s in states]
        return f"Agent Dial: {link or 'not connected'}" + (" - " + ", ".join(counts) if counts else "")

    def items(self):
        app = self.app
        do = lambda fn: lambda *_: app.q.put(("ui", fn))
        level = app.saved.get("brightness", 60)
        entries = app.entries()
        chosen = app.index(entries)
        name = lambda s, a: f"{a['name'][:48]}  ({a.get('where') or s.label})".replace("&", "&&") if s else a["name"]
        radio = lambda text, on, fn: Item(text, do(fn), checked=lambda _: on, radio=True)
        yield Item("Open Agent Dial", do(app.connect), default=True)
        yield Item(self.summary().replace("&", "&&"), None, enabled=False)
        if app.limits:
            yield Item("Used: " + ", ".join(f"{w['name']} {w['percent']}%" for w in app.limits), None, enabled=False)
        yield Menu.SEPARATOR
        yield Item("Agent", Menu(*[radio(name(s, a), i == chosen, lambda k=app.key_of((s, a)): app.select(k))
                                   for i, (s, a) in enumerate(entries)]))
        here = entries[chosen]

        def aim(fn):           # at the agent chosen when the menu opened; not in the middle of a recording
            def go():
                if app.state not in ("listen", "think"):
                    app.target = here
                    fn()
            return do(go)
        if here[1]["status"] != "b" and app.cfg["quick_prompts"]:
            yield Item("Send quick prompt", Menu(*[Item(p[:60].replace("&", "&&"), aim(lambda p=p: app.quick(p)))
                                                   for p in app.cfg["quick_prompts"]]))
        now = here[0].model(here[1]["pane"]) if here[0] else None
        for text, at, choices in app.model_choices(here, now):
            yield Item(text, Menu(*[Item(c, aim(fn), checked=lambda _, on=i == at: on, radio=True)
                                    for i, (c, fn) in enumerate(choices)]))
        able = [(name(s, a), app.key_of((s, a))) for s, a in entries if s and s.keys]

        def tick(text, k, on):
            def ask():             # on its own thread, so the dial keeps working meanwhile
                if sure(text.replace("&&", "&")):
                    app.q.put(("ui", lambda: app.set_auto(k, True)))
            turn_on = lambda *_: threading.Thread(target=ask, daemon=True).start()
            return Item(text, do(lambda: app.set_auto(k, False)) if on else turn_on, checked=lambda _: on)
        yield Item("Auto-approve (until restart)", Menu(*[tick(n, k, k in app.auto) for n, k in able] or
                                                        [Item("No Herdr agents showing", None, enabled=False)]))
        yield Item("Page", Menu(*[radio(self.pages[p], p == app.page, lambda p=p: app.show(p)) for p in app.pages()]))
        yield Item("Screen brightness", Menu(*[radio(f"{b}%", b == level, lambda b=b: app.brightness(b))
                                               for b in sorted({5, 20, 40, 60, 80, 100, level})]))
        yield Menu.SEPARATOR
        if app.home and app.home.light:
            on = app.home.on
            yield Item("Lights", do(app.home.toggle), checked=lambda _: on, enabled=app.home.online)
            level_now = app.home.percent if on else 0
            yield Item("Light level", Menu(*[radio(f"{v}%", v == level_now, lambda v=v: app.home.set(v))
                                             for v in sorted({10, 25, 50, 75, 100, level_now} - {0})]), enabled=app.home.online)
        quiet, deaf = app.audio.muted, app.audio.mic_muted
        steps = range(0, 101, 10)
        yield Item("PC volume", Menu(*[radio(f"{v}%", v == app.audio.volume, lambda v=v: app.audio.turn(v - app.audio.volume))
                                       for v in sorted({*steps, app.audio.volume})]))
        yield Item("Mute PC sound", do(app.audio.toggle_speaker), checked=lambda _: quiet)
        yield Item("Mute microphone", do(app.audio.toggle_mic), checked=lambda _: deaf)
        yield Menu.SEPARATOR
        yield Item("Quit", do(app.leave))
