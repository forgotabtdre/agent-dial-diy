"""Mark done, and what taps and presses do, with stand-ins for T3 Code: python bridge/test_done.py"""
import os
import tempfile
import time
import types

os.environ.setdefault("AGENT_DIAL_DATA", tempfile.mkdtemp())   # agent_dial reads DATA at import: never the real folder

import agent_dial
import t3link

agent_dial.SETTLE_S = 0.3
asked = []


class T3:
    fails = None

    def settle(self, env, thread):
        if T3.fails:
            raise T3.fails
        asked.append((env, thread))
        source.states.pop(thread, None) if env != "stuck" else None


def press(src, agent):
    app = agent_dial.App.__new__(agent_dial.App)
    app.cleared, app.before, app.since, app.sources = set(), {}, {}, [src]
    app.t3, app.target, app.said = T3(), (src, agent), []
    app.set = lambda state, text="", ttl=0: app.said.append((state, text))
    app.background = lambda go: app.said.append(go())
    app.chime = lambda kind: None
    app.mark_done()
    return app


def make(thread, status="d"):
    return types.SimpleNamespace(host="h", online=True, app="X", label="X", thread=thread, states={"p": status},
                                 agents=[{"pane": "p", "name": "n", "status": status}])


source = make(lambda pane: (None, pane))
assert press(source, source.agents[0]).said[-1] == ("sent", "Settled") and asked == [(None, "p")]
source = make(lambda pane: ("stuck", pane))
assert press(source, source.agents[0]).said[-1] == ("failed", "T3 Code didn't settle it")
source = make(lambda pane: (None, pane))
source.online = False                       # an empty list then proves nothing
assert press(source, source.agents[0]).said[-1] == ("failed", "T3 Code didn't settle it")
T3.fails = t3link.SignInNeeded()
assert "Connect T3 Code" in press(source, source.agents[0]).said[-1][1]
T3.fails = RuntimeError("no")
assert press(source, source.agents[0]).said[-1] == ("failed", "T3 Code rejected the request")

source = make(None)
app = press(source, source.agents[0])
assert app.said == [("sent", "Cleared from the dial")] and len(app.entries()) == 1       # only the focused window is left
app.chime_finished()
assert len(app.entries()) == 1
source.states["p"] = source.agents[0]["status"] = "w"
app.chime_finished()
assert len(app.entries()) == 2               # back, now that it works again

sent = []
c = t3link.Client.__new__(t3link.Client)
c.call = lambda tool, **args: sent.append((tool, args))
c.settle(None, "a"), c.settle("e", "b")
assert sent == [("t3_thread_organize", {"action": "settle", "threadId": "a"}),
                ("t3_thread_organize", {"action": "settle", "threadId": "b", "environmentId": "e"})]

# Taps, presses and holds, from the messages the dial sends
def dial(status):
    src = make(lambda pane: (None, pane), status)
    src.model, src.reply, src.keys = lambda pane: None, lambda pane: "All done.", False
    app = agent_dial.App.__new__(agent_dial.App)
    app.cleared, app.sources, app.key, app.page = set(), [src], ("h", "p"), agent_dial.AGENTS
    app.cfg, app.auto, app.t3, app.job, app.records = {"quick_prompts": ["Go"]}, set(), T3(), 0, 0
    app.pressed_at = app.pressing = app.lesson = None
    app.demo = ("", 0)
    app.recording, app.held_at, app.choice, app.sheet, app.actions, app.until = False, 0, 0, [], [], 0
    app.state, app.text, app.done = "idle", "", []
    app.audio = types.SimpleNamespace(talk=lambda *on: None, mic_muted=False)
    app.voice = types.SimpleNamespace(start=lambda: setattr(app, "records", app.records + 1), stop=lambda: b"")
    app.background = lambda go: app.finish(app.job, *go())
    app.mark_done = lambda: (app.done.append(1), app.set("idle"))
    return app


names = lambda app: [n for n, _ in app.actions]
press_knob = lambda app: (app.from_dial({"e": "down"}), app.from_dial({"e": "up"}))
for go in press_knob, lambda app: app.from_dial({"e": "click"}):     # a press and a tap do the same
    app = dial("d")
    go(app)
    assert app.sheet == ["All done."] and names(app) == ["Quick prompts", "Close", "Mark done"]
    assert app.answer_view()["rp"].startswith("< done")
    app.turn(-1)
    assert app.answer_view()["opt"] == ["Mark done"]                 # one click back from the first page
    go(app)
    assert app.done and app.state == "idle"

app = dial("w")
press_knob(app)
assert names(app) == ["Quick prompts", "Close"] and "done" not in app.answer_view()["rp"]
app.turn(-1), press_knob(app)
assert not app.done and app.state == "idle"                          # nothing to mark while it works: Close

assert dial("i").info(None, {"status": "p"}) == ""                   # the microphone shows only when it is muted
app = dial("i")
app.audio.mic_muted = True
assert app.info(None, {"status": "p"}) == "mic off"
app.since = {}
working = {"pane": "p", "status": "w", "started": time.time() - 300}
assert app.info(app.sources[0], working) == "mic off  5 min"
assert app.info(app.sources[0], working | {"context": 82}) == "mic off  ctx 82%"        # all three don't fit

import tray
app.link, app.limits, app.home, app.saved, app.q = None, [], None, {}, types.SimpleNamespace(put=lambda job: job[1]())
app.pages, app.set_auto, app.sources[0].keys = lambda: [0], lambda k, on: said.append(on), True
app.audio.volume, app.audio.muted = 50, False
app.audio.toggle_speaker = app.audio.toggle_mic = lambda: None
tray.threading = types.SimpleNamespace(Thread=lambda target, daemon: types.SimpleNamespace(start=target))
said = []
menu_items = tray.menu(app, agent_dial.PAGE_NAMES)
auto = lambda: next(row for row in menu_items if row[0] == "Auto-approve (until restart)")[4][0]
for answer in False, True:
    tray.sure = lambda name: answer
    auto()[1]()
assert said == [True]                                                # only a yes turns auto-approve on
app.auto.add(("h", "p"))
menu_items = tray.menu(app, agent_dial.PAGE_NAMES)
auto()[1]()
assert said == [True, False]                                         # off needs no asking

app = dial("d")
app.from_dial({"e": "down"})
app.pressed_at -= 0.4
app.from_dial({"e": "up"})
assert app.sheet == ["All done."] and app.records == 1               # a slow press still reads; its recording is dropped

# A microphone that gives nothing is muted, whatever Windows says; a quiet room isn't
voice = agent_dial.Voice({})
for level, silent in (4e-7, True), (1e-4, False):
    voice.chunks = [agent_dial.np.full(8000, level, "float32")]
    assert voice.silent() is silent
voice.chunks = []
assert not voice.silent()

app = dial("d")
app.from_dial({"e": "hold"}), app.from_dial({"e": "held"}), app.from_dial({"e": "up"})
assert app.records == 0 and app.state == "idle"                      # a finger never records
app.from_dial({"e": "click"}), app.turn(-1), app.from_dial({"e": "hold"}), app.from_dial({"e": "up"})
assert app.done and app.records == 0                                 # but a slow tap still picks from a menu

app = dial("d")
app.home, app.limits, app.limits_read = None, [], time.time()
assert app.pages() == [agent_dial.AGENTS, agent_dial.VOLUME]

# During the setup guide's practice nothing is recorded, opened or sent, and afterwards all is as before
app = dial("d")
app.practice(True)
for e in "cw", "down", "up", "click", "next", "down", "held", "up":
    app.from_dial({"e": e})
assert app.state == "idle" and app.records == 0 and not app.done and app.page == agent_dial.AGENTS
app.practice(False)
press_knob(app)
assert app.state != "idle" and app.lesson is None

from practice import Practice
p, shows = Practice(), lambda now: (p.frame(now)["v"], p.view()["done"])
assert shows(0) == ("reply", []) and "Turn" in p.frame(0)["txt"]
p.event("next", 1)
assert shows(1) == ("reply", [])                                     # only the action it asks for counts
p.event("cw", 2)
assert shows(2) == ("idle", ["turn"]) and p.frame(2)["sel"] == 1     # the example moves along
assert "Press" in p.frame(6)["txt"]
p.event("down", 7), p.event("up", 7.1)
assert "example" in p.frame(7.2)["txt"] and "Hold" in p.frame(14)["txt"]
p.event("down", 15)
assert shows(15.2)[0] == "reply" and shows(16)[0] == "listen"
p.event("up", 17)
assert shows(17)[0] == "confirm"
p.event("click", 18)
assert shows(18)[0] == "sent" and "Swipe" in p.frame(22)["txt"]
p.event("prev", 23)
assert p.frame(23)["pg"] == agent_dial.VOLUME and shows(28) == ("reply", ["turn", "press", "hold", "swipe"])

p = Practice()                                                       # the next action counts at once, during an example too
p.event("cw", 1), p.event("cw", 1.5), p.event("down", 2), p.event("up", 2.1)
assert shows(2.2) == ("reply", ["turn", "press"]) and "example" in p.frame(2.2)["txt"]
p.event("down", 3)
assert shows(3.2)[1] == ["turn", "press"] and shows(3.6)[0] == "listen"
p.event("up", 5)
assert shows(5) == ("confirm", ["turn", "press", "hold"])
p.event("down", 5.5), p.event("up", 5.6)
assert shows(5.6)[0] == "sent"
p.event("next", 6)
assert shows(6)[1] == ["turn", "press", "hold", "swipe"] and p.frame(6)["pg"] != agent_dial.AGENTS

# The guide's microphone test opens a muted microphone, as holding the knob does, and mutes it again
app, talked, agent_dial.TRY_S = dial("d"), [], 0


def talk(on, silent=False):
    talked.append(on)
    app.audio.mic_muted = not on and app.muted_before


real, app.muted_before = agent_dial.Voice, True
app.audio = types.SimpleNamespace(talk=talk, mic_muted=True)
app.voice = types.SimpleNamespace(model=True, transcribe=lambda audio: "hello")
agent_dial.Voice = lambda cfg: types.SimpleNamespace(start=lambda: None, stop=lambda: b"", silent=lambda: app.audio.mic_muted)
assert agent_dial.Hooks(app).try_voice() == "hello" and talked == [True, False] and app.audio.mic_muted
hooks, agent_dial.TRY_S = agent_dial.Hooks(app), 60
agent_dial.threading.Timer(1, hooks.stop_voice).start()              # Done ends it early
started = time.time()
assert hooks.try_voice() == "hello" and time.time() - started < 10
agent_dial.Voice = real

# Writing the firmware: the app lets go of the port first, and only a dial it knows keeps its Wi-Fi
import threading


def flashed(answered, others=(), fails=None, stock=None):
    app, did, saved = dial("i"), [], {}
    link = types.SimpleNamespace(kind="USB", where="COM3", close=lambda: did.append("closed"))
    app.link, app.answered, app.fw, app.flashing, app.usb = link, answered, "5.10" if answered else "", False, threading.Lock()
    app.boards, app.cfg["dial_serial"], app.flash = [("AA", "COM3"), *others], "", {"percent": 0, "error": ""}
    app.q = types.SimpleNamespace(put=lambda job: job[1]())
    agent_dial.save_config, agent_dial.find_port = saved.update, lambda serial: dict(app.boards).get(serial)

    def download():
        assert app.link is link              # a failed download leaves the dial as it was
        if not stock:
            raise RuntimeError("No internet")
        return stock

    def write(port, image, keep, percent):
        assert app.flashing and app.link is None and app.dial_state() == "flashing"
        did.append((port, image, keep))
        if fails:
            raise RuntimeError(fails)
    agent_dial.flash = types.SimpleNamespace(version=lambda: "5.11", check=lambda port: did.append("checked"), write=write,
                                             stock=download, IMAGE=types.SimpleNamespace(read_bytes=lambda: "ours"))
    hooks = agent_dial.Hooks(app)
    hooks.flash("AA", stock is not None)
    with hooks.writing:                  # until it has finished
        pass
    assert not app.flashing
    return did, saved, app.flash["error"]


assert flashed(True) == (["closed", "checked", ("COM3", "ours", True)], {}, "")
assert flashed(False, [("BB", "COM5")]) == (["closed", "checked", ("COM3", "ours", False)], {"dial_serial": "AA"}, "")
assert flashed(False, fails="Try again.")[2] == "Try again."
assert flashed(True, stock="theirs") == (["closed", "checked", ("COM3", "theirs", False)], {}, "")
assert flashed(True, stock="") == ([], {}, "No internet")

# A report names no machine, agent, microphone or address
import tempfile
from pathlib import Path
app = dial("i")
app.cfg = agent_dial.DEFAULTS | {"remotes": ["sam@studio"], "microphone": "Yeti Nano", "dial_serial": "AA:BB", "sounds": False,
                                 "home_assistant": {"url": "http://ha.example:8123"}, "quick_prompts": ["Ship it"]}
app.link, app.answered, app.fw, app.flashing, app.boards = types.SimpleNamespace(kind="USB"), True, "5.11", False, [("AA:BB", "COM3")]
app.voice, app.home = types.SimpleNamespace(model=True, failed=False), types.SimpleNamespace(online=False)
app.sources = [types.SimpleNamespace(app="Herdr", online=True, agents=[{"name": "Fix the login page"}], host="sam@studio", there=lambda: True)]
agent_dial.flash.version = lambda: "5.11"
with tempfile.TemporaryDirectory() as folder:
    agent_dial.REPORT_LOG, agent_dial.REPORT_FILE = Path(folder) / "report.log", Path(folder) / "report.txt"
    said = agent_dial.Hooks(app).report()
    assert agent_dial.REPORT_FILE.read_text("utf-8") == said
for word in "studio", "Yeti", "AA:BB", "ha.example", "Ship it", "login":
    assert word not in said, said
for word in "- Dial: ready, USB", "dial 5.11, app 5.11", "- Herdr: shown, online with 1", "- Codex: shown, not found", "sounds=False", "- Other computers: 1":
    assert word in said, said

# A board with the maker's firmware drops the link every few seconds, and still turns out to need firmware
app, clock = dial("i"), [1000]
app.link, app.answered, app.silent, app.linked_at, app.flashing, app.boards = None, False, "", 0, False, [("AA", "COM3")]
app.reader = lambda link: None
real, agent_dial.time = agent_dial.time, types.SimpleNamespace(time=lambda: clock[0])
usb = lambda: types.SimpleNamespace(kind="USB", where="COM3", close=lambda: None)
seen = []
for _ in range(4):
    app.adopt(usb())
    seen.append(app.dial_state())
    clock[0] += 3
    app.drop()
    seen.append(app.dial_state())
    clock[0] += 2
assert seen == ["waiting"] * 6 + ["firmware"] * 2, seen
app.boards = []
assert app.dial_state() == ""                                        # unplugged
app.boards = [("AA", "COM3")]
app.adopt(usb()), app.from_dial({"e": "stat", "fw": "agent-dial 5.11"})
assert app.dial_state() == "ready" and app.fw == "5.11"
app.drop()
assert app.dial_state() == ""
app.adopt(usb())
assert app.dial_state() == "waiting"                                 # a dial that did answer starts afresh
agent_dial.time = real
print("ok")
