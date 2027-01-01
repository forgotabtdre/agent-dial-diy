"""A fake dial on a pty, to check the app without hardware: python bridge/test_dial_mac.py"""
import json
import os
import pty
import resource
import select
import sys
import tempfile
import threading
import time
import unittest.mock

sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("AGENT_DIAL_DATA", tempfile.mkdtemp())   # agent_dial reads DATA at import: never the real folder

import agent_dial
import link


class FakeDial:
    """Stands in for the firmware over a serial port pair: reads frames, sends knob events."""

    def __init__(self):
        self.master, self.slave = pty.openpty()
        self.port = os.ttyname(self.slave)
        self.frames, self.events = [], []
        self.stop = threading.Event()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        buf = b""
        while not self.stop.is_set():
            try:
                ready, _, _ = select.select([self.master], [], [], 0.2)
            except OSError:
                return
            if not ready:
                continue
            try:
                data = os.read(self.master, 4096)
            except OSError:
                return
            if not data:
                return
            buf += data
            *lines, buf = buf.split(b"\n")
            for line in lines:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                self.frames.append(msg)
                if msg.get("e") == "stat" or "q" in msg:
                    self._send({"e": "stat", "fw": "test", "radar": 1, "ip": ""})

    def _send(self, msg):
        os.write(self.master, (json.dumps(msg) + "\n").encode())

    def send(self, event):
        self._send({"e": event})

    def close(self):
        self.stop.set()
        os.close(self.master)
        os.close(self.slave)


def main():
    # A runaway loop once started 10,000 threads and panicked macOS. Each took a socket, so this stops one early.
    resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
    dial = FakeDial()
    # Point the app's port finder at the fake dial.
    real_find = link.find_port
    link.find_port = lambda want_serial="", skip="": dial.port
    agent_dial.find_port = link.find_port

    cfg = dict(agent_dial.DEFAULTS)
    cfg.update({"remotes": [], "local_herdr": False, "t3_code": False, "claude_code": False,
                "codex": False, "home_assistant": None, "sounds": False})
    app = agent_dial.App(cfg)
    app.saved = {"key": "00" * 32}
    os.makedirs(agent_dial.DATA, exist_ok=True)
    agent_dial.STATE_FILE.write_text("{}", "utf-8")      # so save() has somewhere to write
    app.run_link = None

    # Connect the fake dial and run the app's loop for a few seconds.
    threading.Thread(target=app.connector, daemon=True).start()
    threading.Thread(target=app.run, daemon=True).start()
    for _ in range(50):
        if app.link:
            break
        time.sleep(0.1)
    assert app.link, "the app never picked up the dial"
    print("connected over", app.link.kind)
    time.sleep(1)

    # A frame should arrive with the agents and the state.
    deadline = time.time() + 5
    while time.time() < deadline and not any("a" in f for f in dial.frames):
        time.sleep(0.1)
    frames = [f for f in dial.frames if "a" in f]
    assert frames, "no agent frame arrived"
    frame = frames[-1]
    assert frame["v"] == "idle" and "sel" in frame and "pg" in frame
    print("frame ok:", {k: frame[k] for k in ("v", "sel", "pg", "dots") if k in frame})

    # Knob events drive the app.
    app.q.put(("refresh", None))
    time.sleep(0.3)
    dial.send("cw")
    time.sleep(0.3)
    assert app.page == agent_dial.AGENTS
    dial.send("next")
    time.sleep(0.3)
    print("swipe ok, page now", app.page)

    assert threading.active_count() < 40, f"{threading.active_count()} threads: something keeps starting them"
    print("threads ok:", threading.active_count())

    # Apps on this computer need nothing from another one, and are found without a restart.
    alone = agent_dial.App(cfg | {"remotes": ["nobody@192.0.2.1"]})
    t3 = next(s for s in alone.own_apps if s.app == "T3 Code")
    t3.there = lambda: False
    assert "T3 Code" not in alone.installed
    t3.there = lambda: True
    assert "T3 Code" in alone.installed
    assert [s.app for s in alone.own_apps] == [s.app for s in app.own_apps]
    from tray import soon
    assert soon(lambda: 5) == 5 and soon(lambda: time.sleep(5), 0.1) is None      # one that hangs doesn't hold up the menu
    print("works alone")

    # RTS has to drop before DTR, or every connection restarts the dial.
    order, port = [], link._Port()
    with unittest.mock.patch.multiple(link.serial.Serial, _update_rts_state=lambda s: order.append("rts"),
                                      _update_dtr_state=lambda s: order.append("dtr")):
        port._update_dtr_state()
    assert order == ["rts", "dtr"]

    dial.close()
    time.sleep(0.5)          # let the app notice the port went away
    print("ok")


if __name__ == "__main__":
    main()