"""Mark done, and what taps and presses do, with stand-ins for T3 Code: python bridge/test_done.py"""
import time
import types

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
assert press(source, source.agents[0]).said[-1] == ("failed", "T3 Code kept it open")
source = make(lambda pane: (None, pane))
source.online = False                       # an empty list then proves nothing
assert press(source, source.agents[0]).said[-1] == ("failed", "T3 Code kept it open")
T3.fails = t3link.SignInNeeded()
assert "connect T3 Code" in press(source, source.agents[0]).said[-1][1]
T3.fails = RuntimeError("no")
assert press(source, source.agents[0]).said[-1] == ("failed", "T3 Code refused it")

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
    app.pressed_at = app.pressing = app.practice_down = None
    app.lesson, app.learned, app.demo = 0, set(), ("", 0)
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
said, menu = [], tray.Tray.__new__(tray.Tray)
app.link, app.limits, app.home, app.saved, app.q = None, [], None, {}, types.SimpleNamespace(put=lambda job: job[1]())
app.pages, app.set_auto, app.sources[0].keys = lambda: [0], lambda k, on: said.append(on), True
app.audio.volume, app.audio.muted = 50, False
menu.app, menu.pages, menu.shown = app, agent_dial.PAGE_NAMES, None
tray.threading = types.SimpleNamespace(Thread=lambda target, daemon: types.SimpleNamespace(start=target))
auto = lambda: next(i for i in menu.items() if str(i.text).startswith("Auto-approve")).submenu.items[0](None)
for answer in False, True:
    tray.sure = lambda name: answer
    auto()
assert said == [True]                                                # only a yes turns auto-approve on
app.auto.add(("h", "p")), auto()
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

# Practice in the setup guide notices every action, but records, opens and sends nothing
app = dial("b")
app.saved, app.save, app.slip, app.slip_at = {}, lambda: None, 0, 0
app.practice(True)
app.from_dial({"e": "down"}), app.from_dial({"e": "up"})
assert app.learned == {"press"} and app.state == "idle" and app.records == 0
app.from_dial({"e": "down"})
app.practice_down -= 1
app.from_dial({"e": "held"})
assert app.state == "listen"                                         # shown, though nothing is recorded
app.from_dial({"e": "up"}), app.from_dial({"e": "cw"})
assert app.learned == {"press", "hold", "turn"} and app.state == "idle" and app.records == 0 and not app.done
app.practice(False)
press_knob(app)
assert app.state != "idle" and not app.lesson                        # back to normal
print("ok")
