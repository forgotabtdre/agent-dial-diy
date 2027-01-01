"""python bridge/test_tray.py - the menu both trays build from, and the macOS menu bar menu.

The fake app has no dial, no window and no sound: menu() only ever reads it.
On macOS it also checks a few Mac stand-ins: the PATH fix, the default microphone, typing,
the login plist and the Codex refusal. Nothing here touches the real mic, volume, keychain
or Codex folders."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import tray

FIELDS = 5         # (title, action, checked, enabled, submenu)


class FakeSource:
    host, keys, label = "h", True, "local"

    def model(self, pane):
        return ("haiku", [("haiku", lambda: None), ("sonnet", lambda: None)])


class FakeLink:
    kind = "USB"


class FakeAudio:
    """Like PcAudio: the toggles queue a job, so nothing changes until the audio thread runs it."""

    def __init__(self):
        self.jobs = []
        self.volume, self.muted, self.mic_muted = 40, False, False

    def turn(self, step):
        self.jobs.append(("volume", step))

    def toggle_speaker(self):
        self.jobs.append(("speaker", None))

    def toggle_mic(self):
        self.jobs.append(("mic", None))


class FakeWindow:
    def open(self):
        pass


PAGES = ["Agents", "Volume", "Microphone", "Brightness", "Lights", "Print", "Settings", "Usage"]


class Fake:
    """Just enough of App for tray.menu."""

    def __init__(self):
        import queue
        self.q, self.link = queue.Queue(), FakeLink()
        self.sources = [FakeSource()]
        self.agents = [{"pane": "p1", "name": "Claude Code", "status": "b", "where": ""},
                       {"pane": "p2", "name": "T3 Code", "status": "w"}]
        self.key = ("h", "p1")
        self.cfg = {"quick_prompts": ["Continue", "Run the tests"]}
        self.state, self.target, self.page = "idle", None, 0
        self.limits, self.auto, self.home = [], set(), None
        self.audio, self.saved = FakeAudio(), {}
        self.window = None
        self.acted = []

    @staticmethod
    def key_of(entry):
        return (entry[0].host, entry[1]["pane"]) if entry[0] else None

    def index(self, entries):
        keys = [Fake.key_of(e) for e in entries]
        return keys.index(self.key) if self.key in keys else len(keys) - 1

    def entries(self):
        return [(self.sources[0], a) for a in self.agents] + [(None, {"pane": "", "name": "Focused window"})]

    def model_choices(self, entry, now):
        """[(label, chosen, [(choice, action)])], as the real one returns."""
        if not now:
            return []
        return [("Model: haiku", 0, [("haiku", lambda: None), ("sonnet", lambda: None)])]

    def select(self, key):
        self.acted.append(("select", key))

    def connect(self):
        self.acted.append(("connect",))

    def pages(self):
        return [0, 1]              # Agents and Volume

    def quick(self, prompt):
        self.acted.append(("quick", prompt))

    def set_auto(self, key, on):
        self.acted.append(("auto", key, on))

    def show(self, page):
        self.acted.append(("show", page))

    def brightness(self, percent):
        self.acted.append(("brightness", percent))

    def leave(self):
        self.acted.append(("leave",))


def rows(entries, depth=0):
    """Every row, however deep, as (depth, title, row)."""
    for row in entries:
        assert len(row) == FIELDS, f"row has {len(row)} values, not {FIELDS}: {row!r}"
        title = row[0]
        yield depth, "(separator)" if title is None else title, row
        if row[4] is not None:
            assert depth < 3, "submenu deeper than _build handles"
            yield from rows(row[4], depth + 1)


def tops(app, pages):
    """Only the top level, by title: the same rows the menu bar shows first."""
    return {title: row for depth, title, row in rows(tray.menu(app, pages)) if depth == 0}


def check_shape(app, pages):
    """Both trays unpack five values, so every row of every level must have five."""
    seen = 0
    for depth, title, row in rows(tray.menu(app, pages)):
        seen += 1
        assert isinstance(row[2], bool), f"checked is not a bool: {title}"
        assert isinstance(row[3], bool), f"enabled is not a bool: {title}"
    assert seen > 10, f"only {seen} rows: the menu came out nearly empty"
    return seen


def check_actions(app, pages):
    """Firing an item's action must reach the app, through the queue the loop reads."""
    def fire(row, index=None):
        """Pick a row's item, then run what it queues, as the app's loop does."""
        (row[1] if index is None else row[4][index][1])()
        kind, fn = app.q.get_nowait()
        assert kind == "ui", kind
        fn()

    top = tops(app, pages)
    for title in ("Open Agent Dial", "Quit", "Mute computer sound", "Mute microphone"):
        assert title in top, f"no {title} row"
        assert callable(top[title][1]), f"{title} has no action"
        assert top[title][3] is True, f"{title} should be usable"
    assert "Computer volume" in top, "no Computer volume row"
    assert top["Computer volume"][4] is not None, "Computer volume has no submenu"
    fire(top["Computer volume"], 0)                # a step away from the current volume
    assert app.audio.jobs[-1][0] == "volume", app.audio.jobs[-1]
    fire(top["Mute computer sound"])
    assert app.audio.jobs[-1] == ("speaker", None), app.audio.jobs
    fire(top["Mute microphone"])
    assert app.audio.jobs[-1] == ("mic", None), app.audio.jobs
    fire(top["Agent"], 0)                                   # the first agent
    assert ("select", ("h", "p1")) in app.acted, app.acted
    fire(top["Page"], 1)
    assert ("show", 1) in app.acted, app.acted
    fire(top["Screen brightness"], 0)
    assert ("brightness", 5) in app.acted, app.acted
    fire(top["Open Agent Dial"])
    assert ("connect",) in app.acted, app.acted
    fire(top["Quit"])
    assert ("leave",) in app.acted, app.acted


def check_mac(app, pages):
    """The real NSMenu: an item's target must answer the selector it is given."""
    build = tray.Tray(app, pages)
    build.menu = _Menu(build)
    build._build()
    assert build._image(("USB", ("w",))).size().height <= 22, "the icon is taller than the menu bar"
    items = build.menu.items
    assert items, "the menu came out empty"
    assert items[0].title() == "Open Agent Dial", items[0].title()
    assert items[0].action() == tray.ACTION, f"selector is {items[0].action()!r}, not {tray.ACTION!r}"
    assert items[0].target() is build.actions, "the item's target cannot answer the selector"
    assert callable(items[0].representedObject()), "Open Agent Dial holds nothing to do"
    assert any(i.title() == "Agent" for i in items), "no Agent submenu"
    # The action only queues; the app's own loop is what runs it.
    before = len(app.acted)
    items[0].target().agentDialMenu_(items[0])
    assert app.q.qsize() == 1 and len(app.acted) == before, (app.q.qsize(), app.acted)
    app.q.get_nowait()[1]()
    assert ("connect",) in app.acted, app.acted


class _Menu:
    """Stands in for NSMenu, so the menu can be checked without a menu bar."""

    def __init__(self, tray_):
        self.tray, self.items = tray_, []

    def removeAllItems(self):
        self.items.clear()

    def addItem_(self, item):
        self.items.append(item)


def check_windows(app, pages):
    """The real pystray menu, built as the icon builds it, and that Herdr's window is recognized."""
    import agent_dial
    app.agents[0]["name"] = "R&D"
    items = {i.text: i for i in tray.Tray(app, pages).icon.menu.items}
    assert callable(items["Open Agent Dial"]), list(items)
    assert [i.text for i in items["Agent"].submenu.items][0].startswith("R&&D"), "a single & is not shown"

    class Herdr:
        info = {"name": "herdr-app.exe"}
    real, agent_dial.psutil.process_iter = agent_dial.psutil.process_iter, lambda _: [Herdr]
    try:
        assert agent_dial.HerdrCore.app_open()
    finally:
        agent_dial.psutil.process_iter = real


def check_path(app, pages):
    """main() adds the usual user folders to PATH, so tools found from Finder are too."""
    import agent_dial
    env = os.environ["PATH"]
    try:
        os.environ["PATH"] = "/usr/bin:/bin"
        agent_dial.fix_path()
        parts = os.environ["PATH"].split(os.pathsep)
        assert os.path.expanduser("~/.local/bin") in parts, parts
        assert "/opt/homebrew/bin" in parts, parts
        assert "/usr/local/bin" in parts, parts
        before = os.environ["PATH"]
        agent_dial.fix_path()                     # again: nothing is added twice
        assert os.environ["PATH"] == before
    finally:
        os.environ["PATH"] = env


def check_default_mic(app, pages):
    """With no name set, the default microphone is Core Audio's default device, whose id mutes."""
    import plat_audio_mac as audio
    real_get, real_devices = audio._get, audio.devices
    fake = {10: b"\x05\x00\x00\x00", 5: b"MacBook Pro Microphone"}      # default id 5, and its name

    def get(obj, selector, scope=audio.GLOBAL, element=audio.MAIN, size=1024):
        if selector == audio.ca.kAudioHardwarePropertyDefaultInputDevice:
            assert obj == audio.ca.kAudioObjectSystemObject and size == 4
            return 0, fake.get(obj)
        return real_get(obj, selector, scope, element, size)

    audio._get, audio.devices = get, lambda: [(5, "MacBook Pro Microphone", True)]
    try:
        obj, name = audio.Mic().find()
    finally:
        audio._get, audio.devices = real_get, real_devices
    assert obj == 5 and name == "MacBook Pro Microphone", (obj, name)


def check_type_text(app, pages):
    """type_text: whitespace is squashed, lengths are UTF-16 code units, and without
    Accessibility it asks and returns False. Quartz is faked: nothing is typed."""
    import plat_mac
    typed = []

    class Quartz:
        @staticmethod
        def CGEventCreateKeyboardEvent(_src, _key, _down):
            return object()

        @staticmethod
        def CGEventKeyboardSetUnicodeString(event, length, string):
            typed.append((length, string))

        @staticmethod
        def CGEventPost(_tap, event):
            pass

        @staticmethod
        def CGPreflightPostEventAccess():
            return True

        @staticmethod
        def CGRequestPostEventAccess():
            typed.append(("asked",))

        kCGHIDEventTap = 0

    real, sys.modules["Quartz"] = getattr(plat_mac, "Quartz", None), Quartz
    try:
        assert plat_mac.type_text("  hello \n there ") is True
        once = [(1, c) for c in "hello there"]
        assert typed == [pair for each in once for pair in (each, each)], typed   # each: down, then up
        typed.clear()
        Quartz.CGPreflightPostEventAccess = staticmethod(lambda: False)
        assert plat_mac.type_text("x") is False and typed == [("asked",)]      # asks, types nothing
    finally:
        sys.modules["Quartz"] = real


def check_login_item(app, pages):
    """The login item is a plist only: no launchctl, no log paths, --login at the end."""
    import plistlib
    import tempfile
    from pathlib import Path
    import settings
    with tempfile.TemporaryDirectory() as folder:
        settings.LAUNCH_AGENTS, settings.PLIST = Path(folder), Path(folder) / "com.forgotabtdre.agent-dial.plist"
        assert not settings.starts_with_windows()
        settings.start_with_windows(True)
        plist = plistlib.loads(settings.PLIST.read_bytes())
        assert plist["ProgramArguments"][-1] == "--login", plist
        assert "StandardOutPath" not in plist and "StandardErrorPath" not in plist, plist
        assert settings.starts_with_windows()
        settings.start_with_windows(False)
        assert not settings.PLIST.exists() and not settings.starts_with_windows()


def check_codex_refused(app, pages):
    """On the Mac, connecting Codex says so and leaves every folder it was pointed at alone."""
    import direct
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as folder:
        real, direct.CODEX = direct.CODEX, Path(folder)
        try:
            try:
                direct.codex_connect(Path(folder))
                raise SystemExit("codex_connect should refuse on the Mac")
            except ValueError as e:
                assert "macOS" in str(e), str(e)
            assert list(Path(folder).iterdir()) == [], "something was written"
        finally:
            direct.CODEX = real


def main():
    app = Fake()
    print("rows:", check_shape(app, PAGES))
    check_actions(app, PAGES)
    if sys.platform == "darwin":
        app.window = FakeWindow()
        app.acted.clear()
        check_mac(app, PAGES)
        print("mac menu ok")
        check_path(app, PAGES)
        check_default_mic(app, PAGES)
        check_type_text(app, PAGES)
        check_login_item(app, PAGES)
        check_codex_refused(app, PAGES)
        print("mac stand-ins ok")
    elif sys.platform == "win32":
        check_windows(app, PAGES)
        print("windows menu ok")
    print("ok")


if __name__ == "__main__":
    main()