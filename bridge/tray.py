"""Tray icon and menu. Everything it does is handed to the app's own loop.

On macOS this is the menu bar icon: the same menu, built with NSStatusItem."""
import sys
import queue
import threading

IS_MAC = sys.platform == "darwin"

COLOURS = {"b": "#FFA51F", "w": "#3B9EFF", "d": "#35D07F", "i": "#9AA5B1", "": "#4A525C"}
LABELS = {"b": "needs you", "w": "working", "d": "done"}


def picture(status, size=64):
    """The ring icon as an RGBA image."""
    from PIL import Image, ImageDraw
    big = Image.new("RGBA", (size * 4, size * 4))
    draw, u = ImageDraw.Draw(big), size * 4 / 64
    draw.ellipse([2 * u, 2 * u, 62 * u, 62 * u], fill=COLOURS[status])
    draw.ellipse([13 * u, 13 * u, 51 * u, 51 * u], fill="#15191E")
    draw.ellipse([27 * u, 17 * u, 37 * u, 27 * u], fill="white")
    return big.resize((size, size), Image.LANCZOS)


def sure(name):
    """Ask on this computer before an agent may act unasked. No is the default."""
    text = (f"Let {name} run commands and edit files without asking?\n\n"
            "Risky requests still come to you. It ends when Agent Dial restarts.")
    if IS_MAC:
        import plat_mac
        return plat_mac.ask_yes_no("Auto-approve", text)
    import ctypes
    # Yes and No, a warning sign, No chosen, in front of other windows
    return ctypes.windll.user32.MessageBoxW(None, text, "Auto-approve", 0x4 | 0x30 | 0x100 | 0x10000 | 0x40000) == 6


def soon(fn, wait=1):
    """fn's answer, or None if it takes longer: another computer that hangs must not hold up the menu."""
    got = queue.Queue()
    threading.Thread(target=lambda: got.put(fn()), daemon=True).start()
    try:
        return got.get(timeout=wait)
    except queue.Empty:
        return None


def menu(app, pages):
    """The whole menu as plain data: [(title, action, checked, enabled, submenu)], submenus recursive.

    Both trays build from this, so they stay the same. An action takes no arguments; `do` turns an
    app call into one, and is written out in full on every row so the shape stays five values."""
    def do(fn):
        return lambda *_: app.q.put(("ui", fn))
    entries = app.entries()
    chosen = app.index(entries)
    name = lambda s, a: f"{a['name'][:48]}  ({a.get('where') or s.label})" if s else a["name"]
    out = [("Open Agent Dial", do(app.connect), False, True, None),
           (summary(app), None, False, False, None)]
    if app.limits:
        out.append(("Used: " + ", ".join(f"{w['name']} {w['percent']}%" for w in app.limits),
                    None, False, False, None))
    out.append((None, None, False, False, None))                     # a separator

    def aim(fn):           # at the agent chosen when the menu opened; not in the middle of a recording
        def go():
            if app.state not in ("listen", "think"):
                app.target = here
                fn()
        return go
    out.append(("Agent", None, False, True,
                [(name(s, a), do(lambda k=app.key_of((s, a)): app.select(k)), i == chosen, True, None)
                 for i, (s, a) in enumerate(entries)]))
    here = entries[chosen]
    if here[1]["status"] != "b" and app.cfg["quick_prompts"]:
        out.append(("Send quick prompt", None, False, True,
                    [(p[:60], do(aim(lambda p=p: app.quick(p))), False, True, None)
                     for p in app.cfg["quick_prompts"]]))
    now = soon(lambda: here[0].model(here[1]["pane"])) if here[0] else None
    for text, at, choices in app.model_choices(here, now):
        out.append((text, None, False, True,
                    [(c, do(aim(fn)), i == at, True, None) for i, (c, fn) in enumerate(choices)]))
    able = [(name(s, a), app.key_of((s, a))) for s, a in entries if s and s.keys]

    def tick(text, k, on):
        def ask():             # on its own thread, so the dial keeps working meanwhile
            if sure(text):
                app.q.put(("ui", lambda: app.set_auto(k, True)))
        turn_on = lambda *_: threading.Thread(target=ask, daemon=True).start()
        # Turning it off is one step; turning it on asks first, so the action takes no arguments.
        return (text, do(lambda: app.set_auto(k, False)) if on else turn_on, on, True, None)
    out.append(("Auto-approve (until restart)", None, False, True,
                [tick(n, k, k in app.auto) for n, k in able] or [("No Herdr agents showing", None, False, False, None)]))
    out.append(("Page", None, False, True,
                [(pages[p], do(lambda p=p: app.show(p)), p == app.page, True, None) for p in app.pages()]))
    level = app.saved.get("brightness", 60)
    out.append(("Screen brightness", None, False, True,
                [(f"{b}%", do(lambda b=b: app.brightness(b)), b == level, True, None)
                 for b in sorted({5, 20, 40, 60, 80, 100, level})]))
    out.append((None, None, False, False, None))                     # a separator
    if app.home and app.home.light:
        out.append(("Lights", do(app.home.toggle), app.home.on, bool(app.home.online), None))
        level_now = app.home.percent if app.home.on else 0
        out.append(("Light level", None, False, bool(app.home.online),
                    [(f"{v}%", do(lambda v=v: app.home.set(v)), v == level_now, True, None)
                     for v in sorted({10, 25, 50, 75, 100, level_now} - {0})]))
    steps = range(0, 101, 10)
    out.append(("Computer volume", None, False, True,
                [(f"{v}%", do(lambda v=v: app.audio.turn(v - app.audio.volume)), v == app.audio.volume, True, None)
                 for v in sorted({*steps, app.audio.volume})]))
    # The last rows carry their action directly, so the shape is spelled out, not spliced.
    out.append(("Mute computer sound", do(app.audio.toggle_speaker), app.audio.muted, True, None))
    out.append(("Mute microphone", do(app.audio.toggle_mic), app.audio.mic_muted, True, None))
    out.append((None, None, False, False, None))                     # a separator
    out.append(("Quit", do(app.leave), False, True, None))
    return out


def summary(app):
    """What the icon's tooltip says: the link, and how many agents need what."""
    link = app.link.kind if app.link else ""
    states = tuple(a["status"] for _, a in app.entries()[:-1])
    counts = [f"{states.count(s)} {LABELS[s]}" for s in "bwd" if s in states]
    return f"Agent Dial: {link or 'not connected'}" + (" - " + ", ".join(counts) if counts else "")


if IS_MAC:
    import io
    import logging

    from AppKit import (NSImage, NSMenu, NSMenuItem, NSStatusBar, NSApp, NSObject,
                        NSTimer, NSVariableStatusItemLength)
    from Foundation import NSData

    log = logging.getLogger("agent-dial")

    ACTION = "agentDialMenu:"       # one selector, with the colon AppKit needs; the item's
                                    # representedObject says which app call to make

    class _Delegate(NSObject):
        """Rebuilds the menu just before it opens, on AppKit's thread."""

        def menuNeedsUpdate_(self, ns_menu):
            self.tray._build()

    class _Actions(NSObject):
        """The target every item points at. Only queues work; the app's own loop runs it."""

        def agentDialMenu_(self, item):
            fn = item.representedObject()
            if callable(fn):
                fn()

    class Tray:
        """The menu bar icon. Its menu is rebuilt whenever it is about to open."""

        def __init__(self, app, pages):
            self.app, self.pages = app, pages
            self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
            self.menu = NSMenu.alloc().initWithTitle_("Agent Dial")
            self.item.setMenu_(self.menu)
            self.item.button().setToolTip_("Agent Dial")
            self.actions = _Actions.alloc().init()
            self._delegate = _Delegate.alloc().init()
            self._delegate.tray = self
            self.menu.setDelegate_(self._delegate)

        def _build(self):
            self.menu.removeAllItems()
            for title, action, checked, enabled, submenu in menu(self.app, self.pages):
                if title is None and submenu is None:
                    self.menu.addItem_(NSMenuItem.separatorItem())
                    continue
                item = self._item(title, action, checked, enabled)
                if submenu is not None:
                    item.setSubmenu_(self._sub(submenu))
                self.menu.addItem_(item)

        def _sub(self, entries):
            """One level of rows as its own menu. `menu` goes no deeper than this."""
            sub = NSMenu.alloc().initWithTitle_("")
            for title, action, checked, enabled, deeper in entries:
                if title is None and deeper is None:
                    sub.addItem_(NSMenuItem.separatorItem())
                    continue
                item = self._item(title, action, checked, enabled)
                if deeper is not None:        # nothing does this today; built anyway, rather than dropped
                    item.setSubmenu_(self._sub(deeper))
                sub.addItem_(item)
            return sub

        def _item(self, title, action, checked, enabled):
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title or "", None, "")
            item.setState_(1 if checked else 0)
            item.setEnabled_(bool(enabled))
            if action:
                item.setTarget_(self.actions)
                item.setAction_(ACTION)
                item.setRepresentedObject_(action)
            return item

        def start(self):
            NSApp.setActivationPolicy_(1)        # accessory: no Dock icon, menu bar only
            # refresh() runs on the app's thread; AppKit draws the icon from a timer on its own.
            self._timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                0.2, self, "iconTimer:", None, True)
            # A one-shot check whether the icon got a place in the menu bar (on AppKit's thread).
            self._place_timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                5.0, self, "placeCheck:", None, False)

        def placeCheck_(self, _timer):
            """On AppKit's thread: one log line saying whether the icon got a place."""
            frame = self.item.button().window().frame()
            if frame.size.height > 0:
                log.info("tray icon: has a place, frame %s %s %s %s",
                         frame.origin.x, frame.origin.y, frame.size.width, frame.size.height)
            else:
                log.info("tray icon: no place (frame %s %s %s %s); "
                         "a menu bar manager or System Settings > Menu Bar may be hiding it",
                         frame.origin.x, frame.origin.y, frame.size.width, frame.size.height)

        def stop(self):
            """Nothing: the icon goes with the process. This runs off AppKit's thread, where touching it crashes."""

        def refresh(self):
            """Called often from the app's loop; touches the icon only on a change."""
            now = (self.app.link.kind if self.app.link else "",
                   tuple(a["status"] for _, a in self.app.entries()[:-1]))
            if getattr(self, "_shown", None) == now:
                return
            self._shown = now
            # AppKit owns the main thread, so the icon is drawn from a timer there.
            self._want = (now, self._image(now), summary(self.app)[:120])

        @staticmethod
        def _image(now):
            status = next((s for s in "bwd" if s in now[1]), "i") if now[0] else ""
            image = picture(status)
            # NSImage reads PNG data; raw RGBA bytes make no representation at all.
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            ns = NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue())))
            ns.setSize_((18, 18))        # points; the menu bar is about 22 high
            return ns

        def iconTimer_(self, _timer):
            """On AppKit's thread: shows what refresh() last asked for."""
            want = getattr(self, "_want", None)
            if not want:
                return
            self._want = None
            _now, image, tip = want
            self.item.button().setImage_(image)
            self.item.button().setToolTip_(tip)

else:
    import pystray
    from pystray import Menu, MenuItem as Item

    WM_LBUTTONUP, WM_RBUTTONUP, WM_NOTIFY = 0x0202, 0x0205, 0x0400 + 11     # the last is pystray's own

    class _Icon(pystray.Icon):
        def _on_notify(self, wparam, lparam):
            if lparam in (WM_LBUTTONUP, WM_RBUTTONUP):      # either button; always up to date
                self.update_menu()
                super()._on_notify(wparam, WM_RBUTTONUP)

    class Tray:
        def __init__(self, app, pages):
            self.app, self.pages = app, pages
            self.icon = _Icon("agent-dial", picture(""), "Agent Dial", Menu(lambda icon: self.items()))

        def start(self):
            self.icon.run_detached()

        def stop(self):
            self.icon.stop()

        def refresh(self):
            """Called often from the app's loop; touches the icon only on a change."""
            now = (self.app.link.kind if self.app.link else "",
                   tuple(a["status"] for _, a in self.app.entries()[:-1]))
            if getattr(self, "_shown", None) != now:
                self._shown = now
                self.icon.icon = picture(next((s for s in "bwd" if s in now[1]), "i") if now[0] else "")
                self.icon.title = summary(self.app)[:120]

        def items(self):
            """The same menu as `menu`, as pystray items."""
            def build(entries):
                for title, action, checked, enabled, submenu in entries:
                    if title is None and submenu is None:
                        yield Menu.SEPARATOR
                        continue
                    title = title.replace("&", "&&")        # Windows underlines the letter after a single one
                    if submenu is not None:
                        yield Item(title, Menu(*build(submenu)), checked=lambda _, on=checked: on,
                                   enabled=enabled)
                    else:
                        yield Item(title, action, checked=lambda _, on=checked: on, enabled=enabled)
            yield from build(menu(self.app, self.pages))
