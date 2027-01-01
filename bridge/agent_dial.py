"""Agent Dial: agent status and push-to-talk for the USB dial.

Reads agents from Herdr on this computer and on any SSH host in config.json, and from
T3 Code on this computer, mirrors them to the dial, and turns a held knob into a transcribed prompt.
"""
import argparse
import json
import logging
import os
import platform
import queue
import getpass
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import unicodedata
import webbrowser
from multiprocessing.connection import Client, Listener
from pathlib import Path

import numpy as np
import psutil

IS_MAC = sys.platform == "darwin"
if IS_MAC:
    import plat_mac
    from AppKit import NSApp
    NO_WINDOW = 0
    type_text = plat_mac.type_text
else:
    import ctypes
    from ctypes import wintypes

import approve
import connections
import direct
import flash
import question
import reply
import report
import settings
import t3code
import t3link
from home import Home, choices
from link import UsbLink, WifiLink, boards, find_port
from pcaudio import PcAudio
from practice import Practice
from sound import Chimes, quiet
from tray import Tray

if IS_MAC:
    from plat_mac import Vault
else:
    from vault import Vault

ROOT = Path(__file__).resolve().parent.parent
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if not IS_MAC else 0
RATE = 16000
HOLD_S = 0.5           # shorter presses are clicks
HELD_TIMEOUT_S = 1.2   # the dial repeats "held" every 0.2 s while pressed
MAX_RECORD_S = 60
CONFIRM_S = 45
ANSWER_S = 90
SETTLE_S = 8           # threads on linked machines are read every few seconds
AGENTS, VOLUME, MIC, DIAL, LIGHTS, PRINT, SETTINGS, USAGE = range(8)      # page ids shared with the firmware
PAGE_NAMES = ("Agents", "Volume", "Microphone", "Brightness", "Lights", "Print", "Settings", "Usage limits")
FROZEN = getattr(sys, "frozen", False)       # the installed app
if IS_MAC:
    DATA = Path(os.environ.get("AGENT_DIAL_DATA") or Path.home() / "Library/Application Support/Agent Dial")
    PIPE = str(DATA / "control")   # a unix socket, not a named pipe; with DATA, so a test leaves the real one alone
else:
    DATA = Path(os.environ.get("AGENT_DIAL_DATA") or Path(os.environ["LOCALAPPDATA"]) / "Agent Dial")
    PIPE = r"\\.\pipe\agent-dial"
LOG_FILE = DATA / "agent-dial.log"
REPORT_LOG, REPORT_FILE = DATA / "report.log", DATA / "agent-dial-report.txt"
ISSUES = "https://github.com/forgotabtdre/agent-dial-diy/issues/new"
CONFIG_FILE = DATA / "config.json"
STATE_FILE = DATA / "state.json"      # pairing key and brightness; never committed
CONTEXT_FULL = 70      # percent from which an agent's context use is shown on its page
LESSON_S = 90          # practice ends this long after the guide last asked for it; a hidden window asks once a minute
DEMO_S = 3             # how long each color shows
TRY_S = 10             # how long the setup guide's microphone test records, unless Done is pressed
ANSWER_DIAL_S = 15     # a dial is asked every 10 s, so one that is silent for longer has other firmware
GUIDE = "https://github.com/forgotabtdre/agent-dial-diy#flash-the-firmware-by-hand"
MAX_AGENTS = 15        # the dial shows 16 entries; one is this computer's window
try:
    VERSION = (Path(sys._MEIPASS) / "version.txt").read_text("ascii").strip()       # put there by package.ps1 or package-mac.sh
except (AttributeError, OSError):
    VERSION = "from source"
STATUS = {"working": "w", "blocked": "b", "done": "d", "idle": "i"}
REMOTE_PATH = 'PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"; export PATH; '
SSH = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
       "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=2"]
PANE_ID = re.compile(r"[A-Za-z0-9_:.-]{1,64}")
log = logging.getLogger("agent-dial")

DEFAULTS = {
    "local_herdr": True,
    "t3_code": True,
    "claude_code": True,          # sessions in its own app or a terminal
    "codex": True,
    "remotes": [],
    "microphone": "",
    "whisper_model": "small.en",
    "confirm_before_send": True,
    "dial_serial": "",
    "sleep_after_absent_s": 60,   # needs the presence sensor
    "quick_prompts": ["Continue", "Run the tests", "Commit this", "Summarize where things stand",
                      "What do you need from me?"],
    "home_after_s": 20,           # untouched pages return to Agents; 0 for never
    "home_assistant": None,
    "pet": True,                  # the mascot, and which one
    "pet_style": "robot",
    "sounds": True,               # chimes on the computer
    "rotation": 180,              # of the dial's picture, clockwise
    "usage_warning": 90,          # warn when a plan limit is this full, in percent; 0 for never
    "quiet_hours": ["22:00", "08:00"],     # no chimes then; null for never quiet
    "lights_off": ["22:00", "08:00"],      # small lights off and screen dim then; true for just the lights, always; null for never
}


def duration(seconds):
    minutes = max(0, int(seconds)) // 60
    if minutes >= 1440:
        return f"{minutes // 1440} d {minutes % 1440 // 60} h"
    return f"{minutes // 60} h {minutes % 60:02d}" if minutes >= 60 else f"{minutes or '<1'} min"


def ascii_text(s):
    s = s.translate({0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0x2013: "-", 0x2014: "-", 0x2026: "..."})
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


# ---------------------------------------------------------------- Herdr

def topic(title, *programs):
    """What an agent's terminal title says it is working on, or None if it only names a program or folder."""
    title = re.sub(r"^\W+|\s+$", "", title or "")
    plain = lambda s: re.sub(r"[^a-z]|code$", "", (s or "").lower())
    if plain(title) in {"", "claude", "shell", "bash", "zsh", "powershell", *map(plain, programs)} \
            or re.match(r"\w:[\\/]|[\w./-]+$|\S+@\S+:", title) and " " not in title.strip():
        return None
    return title


def parse_agents(line):
    """Agents from one `herdr agent list` response, or None if it isn't one."""
    try:
        found = json.loads(line)["result"]["agents"]
    except (ValueError, KeyError, TypeError):
        return None
    out = []
    for a in found:
        pane = a.get("pane_id", "")
        if PANE_ID.fullmatch(pane):
            name = topic(a.get("terminal_title_stripped"), a.get("agent"), a.get("name")) or a.get("name") or a.get("display_agent") or a.get("agent") or pane
            out.append({"pane": pane, "name": name, "status": STATUS.get(a.get("agent_status"), "u")})
    return out


class Source(threading.Thread):
    """One place agents run, kept current in the background."""
    app = "Herdr"
    enabled = staticmethod(lambda: True)
    there = staticmethod(lambda: True)      # whether its app is installed
    keys = True            # keys can be pressed there: stop, and approve
    types = False          # prompts are typed into its window, not sent
    thread = None          # for T3 Code: (environment, thread id) of one of its panes

    def __init__(self, host, on_change):
        super().__init__(daemon=True, name=f"agents-{host}")
        self.host, self.on_change = host, on_change
        self.agents, self.online = [], None
        self.states = {}       # pane -> status, hidden agents included
        self.label = self.app  # how its agents are labelled: "App", or "App - machine" for another machine

    def publish(self, agents, everything=None):
        self.states = {a["pane"]: a["status"] for a in everything or agents or []}
        online = agents is not None
        if online != self.online and (online or self.enabled() and self.there()):
            log.info("%s: %s %s", self.host, self.app, "connected" if online else "not reachable")
        changed = online != self.online or (agents or []) != self.agents
        self.agents, self.online = agents or [], online
        if changed:
            self.on_change()

    def run(self):
        while True:
            try:
                self.watch()
            except Exception:
                log.exception("%s: watcher failed", self.host)
            self.publish(None)
            time.sleep(5 if self.enabled() else 0.5)

    def question(self, pane):
        r = self.call("read", pane)
        return question.parse(r.stdout.decode("utf-8", "replace")) if r.returncode == 0 else None

    def answer(self, pane, option):
        return self.call("send-keys", pane, option[0]).returncode == 0

    def model(self, pane):
        return None

    def reply(self, pane):
        r = self.call("read", pane)
        return reply.from_screen(r.stdout.decode("utf-8", "replace")) if r.returncode == 0 else ""

    def stop(self, pane):
        return self.call("send-keys", pane, "esc").returncode == 0


class LocalHerdr(Source):
    def __init__(self, on_change):
        super().__init__("This computer", on_change)
        self.there = self.binary

    @staticmethod
    def binary():
        if IS_MAC:
            return shutil.which("herdr")
        alias = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Herdr/bin/herdr.exe"
        return shutil.which("herdr") or (str(alias) if alias.exists() else None)

    def watch(self):
        while self.enabled() and (exe := self.binary()):
            r = subprocess.run([exe, "agent", "list"], capture_output=True, timeout=10, creationflags=NO_WINDOW)
            self.publish(parse_agents(r.stdout.decode("utf-8", "replace")))
            time.sleep(1)

    def call(self, verb, pane, text=None):
        args = [self.binary() or "herdr", "agent", verb, pane] + ([text] if text is not None else [])
        args += ["--source", "visible"] if verb == "read" else []
        return subprocess.run(args, capture_output=True, timeout=20, creationflags=NO_WINDOW)


class HerdrCore(Source):
    """The Herdr desktop app's engine (`hc`) on this computer."""
    AGENTS = {"pi", "claude", "codex", "gemini", "cursor", "devin", "agy", "cline", "omp", "mastracode",
              "opencode", "copilot", "kimi", "kiro", "droid", "amp", "grok", "hermes", "kilo", "qodercli",
              "qwen", "letta", "maki", "muse"}

    def __init__(self, on_change):
        super().__init__("This computer", on_change)
        self.there = self.binary
        self.topics = {}       # terminal -> (what it was doing when asked, when, its topic)

    def add_topics(self, exe, agents):
        """Name each agent after its session. `ls` has no titles, so ask per terminal, but not every second."""
        for a in agents:
            doing, asked, text = self.topics.get(a["pane"], (None, 0, None))
            if doing != a["status"] or time.time() - asked > 5:
                r = self.execute([exe, "get", a["pane"], "--json"], 10)
                try:
                    text = topic(json.loads(r.stdout)["title"], a["name"])
                except (ValueError, KeyError, TypeError):
                    pass         # keep the last one
                self.topics[a["pane"]] = a["status"], time.time(), text
            a["name"] = text or a["name"]
        self.topics = {k: v for k, v in self.topics.items() if any(a["pane"] == k for a in agents)}

    @staticmethod
    def binary(name="herdr-core"):
        if IS_MAC:
            return shutil.which(name)
        fixed = Path(os.environ.get("LOCALAPPDATA", "")) / f"Programs/{name}/{name}.exe"
        return str(fixed) if fixed.exists() else shutil.which(name)

    @staticmethod
    def execute(args, timeout):
        return subprocess.run(args, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)

    @classmethod
    def parse(cls, line):
        try:
            found = json.loads(line)["terminals"]
        except (ValueError, KeyError, TypeError):
            return None
        out = []
        for t in found:
            status = t.get("status")
            status = status.get("state") if isinstance(status, dict) else status
            program = re.sub(r"\.(exe|cmd|ps1)$", "", t.get("agent") or "", flags=re.I)
            # Plain shells and servers report no status; only agents belong here.
            if t.get("state") == "live" and (status or program.lower() in cls.AGENTS):
                machine, _, there = t["address"].rpartition("/")     # "bridge/t7" runs on bridge
                out.append({"pane": t["address"], "name": t.get("name") or program or there,
                            "where": f"Herdr - {machine}" if machine else "Herdr",
                            "status": "b" if status == "error" else STATUS.get(status, "u")})
        return out

    @staticmethod
    def app_open():
        wanted = "herdr app" if IS_MAC else "herdr-app.exe"
        return any((p.info["name"] or "").lower().removesuffix(".exe") == wanted
                   for p in psutil.process_iter(["name"]))

    def watch(self):
        while self.enabled() and (exe := self.binary()):
            # `ls` would start a stopped core; `server status` never does.
            up = self.execute([exe, "server", "status"], 10).returncode == 0
            r = self.execute([exe, "ls", "--json"], 10) if up else None
            found = self.parse(r.stdout.decode("utf-8", "replace")) if r else None
            everything = found
            if found and not self.app_open():
                # Terminals outlive the app's window; keep only those that still matter.
                found = [a for a in found if a["status"] in "wb"]
            self.add_topics(exe, found or [])
            self.publish(found, everything)
            time.sleep(1 if up else 3)

    def call(self, verb, pane, text=None):
        if verb == "focus":
            return self.execute([self.binary("herdr-app") or "herdr-app", "do", "agent.focus",
                                 "--terminal", pane], 10)
        if verb == "read":
            return self.execute([self.binary(), "read", pane, "--lines", "0"], 10)
        if verb == "send-keys":
            return self.execute([self.binary(), "keys", pane, text], 10)
        # hc holds a send for up to 60 s while someone is typing there.
        return self.execute([self.binary(), "send", pane, "--", text], 75)


class RemoteHerdr(Source):
    """One persistent SSH connection streams state; actions use their own."""

    def __init__(self, host, on_change):
        super().__init__(host, on_change)
        self.label = f"Herdr - {host}"

    def watch(self):
        if not self.enabled():
            return
        loop = REMOTE_PATH + 'while :; do herdr agent list 2>/dev/null | tr -d "\\n"; echo || exit; sleep 1; done'
        p = subprocess.Popen(SSH + ["-n", self.host, loop], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        try:
            for raw in p.stdout:
                if not self.enabled():
                    break
                found = parse_agents(raw.decode("utf-8", "replace"))
                # Always-on hosts would fill the dial with idle agents.
                self.publish(found and [a for a in found if a["status"] in "wb"], found)
        finally:
            p.kill()

    def call(self, verb, pane, text=None):
        if not PANE_ID.fullmatch(pane):
            raise ValueError("unexpected pane id")
        # Spoken text travels on stdin so the remote shell never parses it.
        cmd = REMOTE_PATH + f"herdr agent {verb} {pane}" + (' "$(cat)"' if text is not None else "") + \
            (" --source visible" if verb == "read" else "")
        return subprocess.run(SSH + [self.host, cmd], input=(text or "").encode(), capture_output=True,
                              timeout=25, creationflags=NO_WINDOW)


class T3Code(Source):
    """T3 Code on this computer, or on a remote. One "agent" is one open thread."""
    app = "T3 Code"
    keys = False           # `t3` can neither stop a thread nor answer an approval

    def __init__(self, on_change, machine=None):
        super().__init__(f"T3 Code {machine}" if machine else "T3 Code", on_change)
        self.machine = machine
        self.there = (lambda: True) if machine else t3code.installed
        if machine:
            self.label = f"T3 Code - {machine}"
        self.at = t3code.There(SSH + [machine], REMOTE_PATH, NO_WINDOW) if machine else t3code.HERE

    def watch(self):
        while self.enabled():
            try:
                up = self.at.running()
                found = t3code.threads(self.at) if up else None
            except OSError:          # the other machine can't be reached
                up = found = None
            self.publish(found)
            time.sleep(1 if up else 5 if self.machine else 3)

    def question(self, pane):
        return t3code.question(pane, self.at)

    def reply(self, pane):
        return t3code.reply(pane, self.at)

    def model(self, pane):
        try:
            return t3code.model(pane, self.at)
        except Exception as e:       # its files may change shape; everything else still works
            log.warning("T3 Code model list: %s", type(e).__name__)
            return None

    def thread(self, pane):
        return self.at.env, pane

    def configure(self, pane, now, slug, level=None):
        return t3code.configure(pane, now, slug, level, NO_WINDOW, self.at).returncode == 0

    def answer(self, pane, option):
        return t3code.was_answer(t3code.send(pane, option[1], NO_WINDOW, self.at))

    def call(self, verb, pane, text=None):
        if verb == "focus":      # `t3` can open a project on this computer, not one thread
            if self.machine:
                return subprocess.CompletedProcess([], f"Open it in T3 Code: it runs on {self.machine}")
            root = next(a["root"] for a in self.agents if a["pane"] == pane)
            return self.at.command(["app", root], flags=NO_WINDOW)
        return t3code.send(pane, text, NO_WINDOW, self.at)


class T3Links(Source):
    """Threads in every environment linked to this computer's T3 Code, wherever it runs."""
    app = "T3 Code"
    keys = False

    def __init__(self, on_change, client, covered):
        super().__init__("T3 Code links", on_change)
        self.client, self.covered = client, covered       # covered(): environments already read over SSH
        self.enabled = lambda: client.signed_in
        self.links, self.linked_at = [], 0                # for the connections window too
        self.last, self.news = {}, {}                     # what each thread was doing; how it ended, until read

    def watch(self):
        while self.enabled():
            try:
                if time.time() - self.linked_at > 30:
                    self.links, self.linked_at = self.client.environments(), time.time()
                self.publish(self.look())
            except t3link.SignInNeeded:
                log.warning("T3 Code links: the sign-in ended; connect again under Connections in the menu")
            except (OSError, RuntimeError, ValueError, KeyError) as e:
                if self.online is not False:
                    log.warning("T3 Code links: %s", str(e)[:150] or type(e).__name__)
                self.linked_at = 0
                self.publish(None)
            time.sleep(3)

    def look(self):
        out, seen = [], {}
        for link in self.links:
            env = link["environmentId"]
            if link["status"] != "reachable" or env in self.covered():
                continue
            for t in self.client.threads(env):
                pane, state = f"{env}|{t['id']}", t["state"]
                seen[pane] = state
                if self.last.get(pane) == "w" and state in ("completed", "failed"):
                    self.news[pane] = "d" if state == "completed" else "b"
                elif state in "wb":
                    self.news.pop(pane, None)
                out.append({"pane": pane, "name": t["name"], "where": f"T3 Code - {link['label']}", "created": t["created"],
                            "updated": t["updated"], "status": state if state in "wb" else self.news.get(pane, "i")})
        self.last = seen
        self.news = {k: v for k, v in self.news.items() if k in seen}
        return t3code.busiest(out)

    def thread(self, pane):
        return tuple(pane.split("|", 1))

    def question(self, pane):
        if self.news.get(pane) == "b":                    # a failed run, not a question
            self.news.pop(pane)
            return None
        asked = self.client.asked(*pane.split("|", 1))
        return asked and asked[2]

    def answer(self, pane, option):
        return self.client.answer(*pane.split("|", 1), option[1])

    def reply(self, pane):
        self.news.pop(pane, None)                         # read, so no longer news
        return self.client.reply(*pane.split("|", 1))

    def call(self, verb, pane, text=None):
        if verb == "focus":
            return subprocess.CompletedProcess([], "Open it in T3 Code: it runs on another computer")
        try:
            self.client.send(*pane.split("|", 1), text)
        except Exception as e:
            return subprocess.CompletedProcess([], 1, b"", (str(e) or type(e).__name__).encode())
        return subprocess.CompletedProcess([], 0, b"", b"")


class Direct(Source):
    """Sessions in an agent's own app or a plain terminal. Prompts are typed into its window, never submitted."""
    keys = False
    types = True

    def __init__(self, on_change):
        super().__init__(self.app, on_change)
        self.enabled, self.found, self.unread = lambda: True, {}, set()

    def show(self, sessions):
        before, self.found = self.found, {s["id"]: s for s in sessions}
        for sid, s in self.found.items():
            if s["state"] != "i":
                self.unread.discard(sid)
            elif before.get(sid, s)["state"] == "w":
                self.unread.add(sid)
        self.unread &= set(self.found)
        self.publish([{"pane": sid, "name": s["name"], "where": f"{self.app.split()[0]} {s['where']}", "status": "d" if sid in self.unread else s["state"]}
                      for sid, s in self.found.items()])

    def forward(self, pane):
        pid = self.found.get(pane, {}).get("pid")
        if not pid:
            return False
        return direct.bring_forward(pid) if not IS_MAC else plat_mac.bring_forward(pid)

    def question(self, pane):            # not readable from here, so show it on the computer
        self.forward(pane)
        return None

    def reply(self, pane):
        self.unread.discard(pane)
        return self.last(pane)

    def call(self, verb, pane, text=None):
        if not self.forward(pane):
            return subprocess.CompletedProcess([], "Could not bring its window forward" if verb == "focus" else 1, b"",
                                               b"its window did not come forward")
        if verb == "prompt" and not type_text(text):
            return subprocess.CompletedProcess([], 1, b"",
                                               b"macOS blocked typing; allow Agent Dial in Privacy & Security"
                                               if IS_MAC else b"Windows blocked typing")
        return subprocess.CompletedProcess([], 0, b"", b"")


class ClaudeCode(Direct):
    app = "Claude Code"
    there = staticmethod(direct.claude_program)

    def watch(self):
        seen, asked = None, 0
        while self.enabled() and direct.claude_program():
            now = direct.claude_touched()
            if now != seen or time.time() - asked > 10:
                seen, asked = now, time.time()
                found = direct.claude_sessions(NO_WINDOW)
                self.publish(None) if found is None else self.show(found)
            time.sleep(1)

    def last(self, pane):
        return direct.claude_reply(pane)


class Codex(Direct):
    app = "Codex"
    there = staticmethod(lambda: direct.CODEX.is_dir())

    def watch(self):
        sessions, on, checked = direct.CodexSessions(DATA / "codex"), False, 0
        while self.enabled():
            if time.time() - checked > 5:
                on, checked = direct.codex_connected(), time.time()
            if not on:
                self.publish(None)
            else:
                sessions.read()
                self.show(sessions.sessions())
            time.sleep(1)

    def last(self, pane):
        return self.found.get(pane, {}).get("reply", "")


# ---------------------------------------------------------------- Typing

if not IS_MAC:
    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("pad", ctypes.c_byte * 32)]

    class _INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    def type_text(text):
        """Type into the focused window. Never presses Enter."""
        units = np.frombuffer(" ".join(text.split()).encode("utf-16-le"), dtype="<u2")
        items = []
        for u in units:
            for flags in (0x0004, 0x0004 | 0x0002):
                items.append(_INPUT(type=1, ki=_KEYBDINPUT(0, int(u), flags, 0, 0)))
        arr = (_INPUT * len(items))(*items)
        return ctypes.windll.user32.SendInput(len(items), arr, ctypes.sizeof(_INPUT)) == len(items)


# ---------------------------------------------------------------- Voice

class Voice:
    failed = False                # the model could not be loaded, such as with no internet the first time
    devices = threading.RLock()   # PortAudio's device list, which is remade when it has gone stale

    def __init__(self, cfg):
        self.cfg, self.model, self.stream = cfg, None, None
        self.chunks, self.level = [], 0
        self.lock = threading.Lock()

    @staticmethod
    def microphones():
        """Device names, without the number that changes with the USB port: "Microphone (2- Name)"."""
        try:
            import sounddevice as sd
            if IS_MAC:
                from plat_audio_mac import microphones
                return microphones()
            with Voice.devices:
                apis, found = sd.query_hostapis(), sd.query_devices()
            return sorted({re.sub(r"^.*?\((?:\d+- )?(.*)\)$", r"\1", d["name"]) for d in found
                           if d["max_input_channels"] and "WASAPI" in apis[d["hostapi"]]["name"]})
        except Exception as e:
            log.warning("could not list microphones: %s", type(e).__name__)
            return []

    def load(self):
        with self.lock:
            if self.model is None or self.loaded != self.cfg["whisper_model"]:
                from faster_whisper import WhisperModel
                started, self.loaded = time.time(), self.cfg["whisper_model"]
                try:
                    self.model = WhisperModel(self.loaded, device="cpu", compute_type="int8")
                except Exception:
                    self.failed = True
                    raise
                self.failed = False
                log.info("speech model ready in %.1fs", time.time() - started)
        return self.model

    def device(self):
        """The configured microphone, else the system default input."""
        import sounddevice as sd
        want = self.cfg["microphone"].lower()
        for i, d in enumerate(sd.query_devices()):
            if not d["max_input_channels"]:
                continue
            if not IS_MAC and "WASAPI" not in sd.query_hostapis()[d["hostapi"]]["name"]:
                continue
            if want and want in d["name"].lower():
                return i, None if IS_MAC else sd.WasapiSettings(auto_convert=True)
        return None, None

    def start(self):
        import sounddevice as sd
        self.chunks, self.level = [], 0

        def grab(data, _frames, _time, _status):
            self.chunks.append(data[:, 0].copy())
            rms = float(np.sqrt(np.mean(data ** 2)))
            self.level = int(min(100, max(0, (20 * np.log10(rms + 1e-6) + 55) * 2.2)))

        def begin():
            dev, extra = self.device()
            stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", device=dev,
                                    extra_settings=extra, callback=grab)
            try:
                stream.start()
            except Exception:
                stream.close()
                raise
            self.stream = stream

        with self.devices:
            self.stop()
            self.chunks = []
            try:
                if self.cfg["microphone"] and self.device()[0] is None:
                    raise LookupError("not in the device list")
                begin()
            except Exception as e:
                # The list is made once, so plugging something in or out can leave it wrong. Make a new one.
                log.info("microphone: %s; looking again", str(e)[:90])
                sd._terminate()
                sd._initialize()
                if self.cfg["microphone"] and self.device()[0] is None:
                    log.warning("microphone %r not found, using the default", self.cfg["microphone"])
                begin()

    def silent(self):
        """Whether the recording so far holds no sound at all. Muted gives under 1e-6, a quiet room 1e-4."""
        chunks = list(self.chunks)
        return bool(chunks) and float(np.sqrt(np.mean(np.concatenate(chunks) ** 2))) < 3e-6

    def stop(self):
        stream, self.stream = self.stream, None
        if stream:
            stream.stop()
            stream.close()
        return np.concatenate(self.chunks) if self.chunks else np.zeros(0, "float32")

    def transcribe(self, audio):
        if len(audio) < RATE * 0.3:
            return ""
        segments, _ = self.load().transcribe(audio, beam_size=5, vad_filter=True,
                                             condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segments).strip()


# ---------------------------------------------------------------- Connections window

class Hooks:
    """What the window may ask and do. Called from its server's threads, so changes go through the app's queue."""

    def __init__(self, app):
        self.app, self.run, self.testing, self.writing = app, time.time(), threading.Lock(), threading.Lock()
        self.said = threading.Event()        # Done was pressed in the microphone test

    def on_loop(self, fn):
        """Run fn on the app's own loop and wait for it, so the state sent back already shows it."""
        done = threading.Event()

        def go():
            try:
                fn()
            finally:
                done.set()
        self.app.q.put(("ui", go))
        done.wait(3)

    def restart(self):
        return self._restart()

    def _restart(self, **changes):
        if self.app.flashing:
            raise ValueError("Firmware is being flashed. Try again when it's done.")

        def go():
            if changes:
                save_config(changes)
            self.app.reshow = True       # asked for in the window, so it comes back with the new copy
            self.app.leave(restart=True)
        self.on_loop(go)
        return "restarting"

    # -- what to show
    def state(self):
        app, link, cfg, home = self.app, self.app.link, self.app.cfg, self.app.home
        shown = [a["status"] for _, a in app.entries()[:-1]]
        return {
            "run": self.run,           # changes with a restart
            "version": VERSION,
            "setup": bool(app.saved.get("setup")),       # the guide has not been finished yet
            "link": link.kind if link else "",
            "dial": app.dial_state(),
            "boards": [{"serial": serial, "port": port, "dial": bool(link and app.answered and link.where == port)} for serial, port in app.boards],
            "fw": {"has": app.fw, "new": flash.version(), "old": flash.older(app.fw, flash.version())},
            "flash": app.flash,
            "lesson": app.lesson.view() if app.lesson else None,
            "voice": "ready" if app.voice.model else "failed" if app.voice.failed else "loading",
            "brightness": app.saved.get("brightness", 60),
            "agents": {name: shown.count(s) for s, name in (("b", "need you"), ("w", "working"), ("d", "done"), ("i", "idle"))},
            "apps": {"herdr": self.agents_app("Herdr"), "t3": self.agents_app("T3 Code"),
                     "claude": self.own_app("Claude Code"), "codex": self.own_app("Codex")},
            "codex": direct.codex_connected(),
            "t3": {"on": app.t3.signed_in, "text": self.t3_links()},
            "machines": [self.machine(h) for h in cfg["remotes"]],
            "home": {"set": bool(home), "on": bool(home and home.online), "token": bool(app.vault.load("home_assistant")),
                     "cfg": cfg["home_assistant"] or {}},
            "settings": [{"key": key, "label": label, "options": [t for t, _ in choices],
                          "now": next(t for t, v in choices if v == app.setting(key))}
                         for key, label, choices in settings.listing(app)],
            "prompts": cfg["quick_prompts"],
        }

    def agents_app(self, kind):
        """Whether an app's agents are shown, and where it is running."""
        found = [s for s in self.app.sources if s.app == kind]
        up = {getattr(s, "machine", None) or (s.host if kind == "Herdr" else "This computer")
              for s in found if s.online and s is not self.app.t3_links}
        up |= {l["label"] for l in self.app.t3_links.links if l["status"] == "reachable"
               and self.app.t3_links.online} if kind == "T3 Code" else set()
        there = kind in self.app.installed
        if not self.app.cfg[settings.APPS[kind]]:
            return {"shown": False, "there": there, "state": "", "text": "Hidden from the dial"}
        if up:
            return {"shown": True, "there": there, "state": "on", "text": "Connected on " + ", ".join(sorted(up, key=lambda h: (h != "This computer", h)))
                    .replace("This computer", "this computer")}
        return {"shown": True, "there": there, "state": "off" if there else "", "text": "Installed, but not running" if there else "Not found on this computer"}

    def own_app(self, kind):
        """Claude Code and Codex outside Herdr and T3 Code."""
        source = next(s for s in self.app.sources if s.app == kind)
        there, shown = bool(source.there()), self.app.cfg[settings.APPS[kind]]
        if not there:
            state, text = "", "Not found on this computer"
        elif not shown:
            state, text = "", "Hidden from the dial"
        elif kind == "Codex" and not direct.codex_connected():
            state, text = "", "Not connected"
        elif not source.online:
            state, text = "off", "Not responding"
        else:
            n = len(source.agents)
            state, text = "on", f"{n} session{'' if n == 1 else 's'} in its own app or a terminal" if n else "No open sessions"
        return {"shown": shown, "there": there, "state": state, "text": text}

    def machine(self, host):
        mine = [s for s in self.app.sources if host in (s.host, getattr(s, "machine", None))]
        up = sorted(s.app for s in mine if s.online)
        if up:
            return {"host": host, "state": "on", "text": " and ".join(up)}
        if not any(s.enabled() for s in mine):
            return {"host": host, "state": "", "text": "Hidden from the dial"}
        return {"host": host, "state": "off", "text": "Not reachable, or Herdr and T3 Code aren't running"}

    def t3_links(self):
        if not self.app.t3.signed_in:
            return ""
        links, over_ssh = self.app.t3_links.links, self.app.t3_links.covered()
        return ", ".join(l["label"] + (" (read over SSH)" if l["environmentId"] in over_ssh else
                                       "" if l["status"] == "reachable" else " (not reachable)")
                         for l in links) or "No other computer is linked yet"

    # -- settings
    def change(self, key, text):
        choices = next(c for k, _, c in settings.listing(self.app) if k == key)
        value = next(v for t, v in choices if t == text)
        self.on_loop(lambda: self.app.change(key, value))

    def show(self, name, on):
        key = {"herdr": "local_herdr", "t3": "t3_code", "claude": "claude_code", "codex": "codex"}[name]
        now = {k: self.app.cfg[k] for k in settings.PAIRS["apps"]} | {key: bool(on)}
        self.on_loop(lambda: self.app.change("apps", tuple(now.values())))

    def brightness(self, percent):
        self.on_loop(lambda: self.app.brightness(min(100, max(5, int(percent)))))

    def prompts(self, text):
        found = connections.lines(text)

        def go():
            self.app.cfg["quick_prompts"] = found
            save_config({"quick_prompts": found})
        self.on_loop(go)
        return "Saved."

    # -- the setup guide
    def setup(self, on):
        def go():
            self.app.saved["setup"] = bool(on)
            self.app.save()
        self.on_loop(go)

    def lesson(self, on, again=False):
        self.on_loop(lambda: self.app.practice(on, again))

    def lights(self, status):
        """Show on the dial and its ring what an agent with this status looks like."""
        if status not in ("b", "w", "d"):
            raise ValueError("Unknown status.")
        self.on_loop(lambda: setattr(self.app, "demo", (status, time.time() + DEMO_S)))

    def open_guide(self):
        webbrowser.open(GUIDE)

    def flash(self, serial, stock=False):
        """Put the app's own firmware, or the maker's, on this board. Returns at once; the state then tells how it goes."""
        app = self.app
        port = dict(app.boards).get(serial)
        if not port:
            raise ValueError("Board disconnected. Plug it back in and try again.")
        if not stock and not flash.version():
            raise ValueError("No firmware is included in this copy of Agent Dial.")
        if app.recording:
            raise ValueError("The dial is recording. Release the knob and try again.")
        if not self.writing.acquire(blocking=False):
            raise ValueError("Firmware is already being flashed.")
        keep = bool(not stock and app.link and app.answered and app.link.where == port)      # an update: the dial keeps its Wi-Fi
        app.flash = {"percent": 0, "error": "", "now": "Downloading stock firmware..." if stock else "Checking the board. This can take 10 seconds..."}
        with app.usb:                    # from here on, the connector leaves the port alone
            app.flashing = True
        threading.Thread(target=self._flash, args=(serial, keep, stock), daemon=True).start()

    def _flash(self, serial, keep, stock):
        app = self.app

        def go():
            app.practice(False)
            app.drop()
            if not stock and (len(app.boards) > 1 or app.cfg["dial_serial"]):            # so the app stays with this one
                app.cfg["dial_serial"] = serial
                save_config({"dial_serial": serial})

        def port():
            until = time.time() + 5
            while time.time() < until:
                if found := find_port(serial):       # by serial number each time: a port can change
                    return found
                time.sleep(0.3)
            raise RuntimeError("Dial disconnected. Plug it back in and try again.")
        error = ""
        try:
            image = flash.stock() if stock else flash.IMAGE.read_bytes()      # before the dial is let go
            app.flash.update(now="Checking the board. This can take 10 seconds...")
            self.on_loop(go)
            log.info("flashing firmware %s, %s", "from Elecrow" if stock else flash.version(), "keeping the dial's settings" if keep else "from scratch")
            flash.check(port())
            time.sleep(1.5)              # it has just restarted
            flash.write(port(), image, keep, lambda n: app.flash.update(percent=n))
            log.info("firmware written")
        except RuntimeError as e:
            error = str(e)
        except Exception as e:
            log.exception("flashing failed")
            error = f"Flashing failed ({type(e).__name__}). See the log on the General page."
        finally:
            app.flash = {"percent": 0, "error": error, "now": ""}
            app.silent, app.flashing = "", False         # wait for its answer afresh
            self.writing.release()

    def load_voice(self):
        self.app.voice.failed = False
        threading.Thread(target=self.app.voice.load, daemon=True).start()

    def try_voice(self):
        """Record a few seconds and return what was heard. Nothing is kept or sent anywhere."""
        if self.app.voice.model is None:
            raise ValueError("The speech model is still loading. Try again shortly.")
        if self.app.recording:
            raise ValueError("The dial is recording. Release the knob and try again.")
        if not self.testing.acquire(blocking=False):
            raise ValueError("A microphone test is already running.")
        self.said.clear()
        try:
            ear, audio_control = Voice(self.app.cfg), self.app.audio
            try:
                audio_control.talk(True)         # as holding the knob does: opens a muted microphone, and mutes it after
                until = time.time() + 2
                while audio_control.mic_muted and time.time() < until:
                    time.sleep(0.05)
                ear.start()
                time.sleep(0.5)
                if ear.silent():
                    audio_control.talk(True, True)
                self.said.wait(TRY_S)
            except Exception as e:
                log.error("microphone test failed: %s", e)
                raise RuntimeError("Can't open the microphone. Select another one.") from None
            finally:
                silent, audio = ear.silent(), ear.stop()
                still_muted = audio_control.mic_muted
                audio_control.talk(False)
            if still_muted:
                raise RuntimeError("Can't unmute the microphone. Check the sound settings.")
            if silent:
                raise RuntimeError("No sound detected. Check that the right microphone is selected.")
            heard = self.app.voice.transcribe(audio)
        finally:
            self.testing.release()
        if not heard:
            raise RuntimeError("No speech detected. Move closer to the microphone and try again.")
        return heard

    def stop_voice(self):
        self.said.set()

    # -- machines
    def check_host(self, host):
        r = subprocess.run(SSH + ["-n", host, REMOTE_PATH + "for p in herdr t3 python3; do command -v $p >/dev/null && echo $p; done; true"],
                           capture_output=True, timeout=30, creationflags=NO_WINDOW)
        said = r.stderr.decode("utf-8", "replace")
        if r.returncode:
            raise ValueError(f"{host} " + ("isn't a known host. Connect to it once in a terminal and accept its fingerprint." if "Host key" in said else
                                           "rejected your SSH key." if "Permission denied" in said else "could not be reached."))
        has = set(r.stdout.decode().split())
        if "t3" in has and "python3" not in has and "herdr" not in has:
            raise ValueError(f"{host} has T3 Code but not python3, which is required.")
        if not has & {"herdr", "t3"}:
            raise ValueError(f"{host} is reachable, but Herdr and T3 Code weren't found on it.")

    def add_machine(self, host):
        hosts, _ = connections.check(host, {"url": ""})
        if len(hosts) != 1:
            raise ValueError("Enter one computer in the form name@computer.")
        if hosts[0] in self.app.cfg["remotes"]:
            raise ValueError("That computer is already added.")
        self.check_host(hosts[0])
        return self._restart(remotes=self.app.cfg["remotes"] + hosts)

    def remove_machine(self, host):
        return self._restart(remotes=[h for h in self.app.cfg["remotes"] if h != host])

    # -- T3 Code links
    def t3_connect(self):
        self.app.t3.sign_in()
        self.app.t3_links.linked_at = 0
        log.info("T3 Code links: connected")
        return "Connected."

    def t3_disconnect(self):
        self.app.t3.sign_out()
        log.info("T3 Code links: disconnected")

    def t3_add(self, url, code, access):
        url, code = url.strip(), code.strip()
        if not re.fullmatch(r"https?://[^\s]+", url) or not re.fullmatch(r"\S+", code):
            raise ValueError("Enter the address (http://... or https://...) and the code.")
        if access not in ("read-only", "approval-required", "auto-accept-edits", "auto", "full-access"):
            raise ValueError("Select what agents may do.")
        r = t3code.command(["environment", "link", "--access", access, "--from", "-"], f"{url} {code}\n", 60, NO_WINDOW)
        if r.returncode:
            said = " ".join((r.stderr or r.stdout).decode("utf-8", "replace").replace(code, "...").split())
            raise RuntimeError("T3 Code couldn't link the computer: " + said[:200])
        self.app.t3_links.linked_at = 0
        log.info("T3 Code: linked another machine")
        return "Linked." if self.app.t3.signed_in else "Linked. Now press Connect to show it on the dial."

    # -- Codex
    def codex_connect(self):
        said = direct.codex_connect(DATA)
        log.info("Codex: hooks added")
        return said

    def codex_disconnect(self):
        direct.codex_disconnect()
        log.info("Codex: hooks removed")

    # -- Home Assistant
    def test_home(self, cfg, token):
        _, ha = connections.check("", cfg | {"light": "", "printer": ""})
        if not ha:
            raise ValueError("Enter the address first.")
        lights, printers = choices(ha, lambda: token.strip() or self.app.vault.load("home_assistant"), SSH, NO_WINDOW)
        return {"lights": lights, "printers": printers}

    def save_home(self, cfg, token):
        token = token.strip()
        _, ha = connections.check("", cfg)
        if not ha:
            raise ValueError("Enter the address first.")
        if "token_item" not in ha and not token and not self.app.vault.load("home_assistant"):
            raise ValueError("Enter a token first.")
        if not token.isprintable() or " " in token:
            raise ValueError("The token can't contain spaces.")
        if token:
            self.app.vault.save("home_assistant", token)
        return self._restart(home_assistant=ha)

    def remove_home(self):
        self.app.vault.forget("home_assistant")
        return self._restart(home_assistant=None)

    # -- the dial and this program
    def wifi(self, name, password):
        if not (self.app.link and self.app.link.kind == "USB"):
            raise ValueError("Connect the dial by USB first.")
        self.app.q.put(("wifi", {"ssid": name.strip(), "pass": password, "key": self.app.saved["key"]}))
        return "Wi-Fi settings sent to the dial." if name.strip() else "Wi-Fi settings removed from the dial."

    def reset_dial(self):
        self.on_loop(self.app.reset_dial)

    def report(self):
        """Save a report for a GitHub issue and return it. See report.py for what it leaves out."""
        app, cfg = self.app, self.app.cfg
        home = app.home
        text = report.write([
            ("Agent Dial", VERSION),
            ("macOS", f"{platform.mac_ver()[0]}, {platform.machine()}") if IS_MAC else
            ("Windows", f"{platform.release()}, {platform.version()}, {platform.machine()}"),
            ("Dial", f"{app.dial_state() or 'not found'}, {app.link.kind if app.link else 'not connected'}"),
            ("Firmware", f"dial {app.fw or 'unknown'}, app {flash.version() or 'none'}"),
            ("ESP32 boards on USB", len(app.boards)),
            ("Speech model", f"{report.safe(cfg['whisper_model'])}, {'ready' if app.voice.model else 'failed' if app.voice.failed else 'loading'}"),
            ("Microphone", "chosen by name" if cfg["microphone"] else "system default"),
            *((name, f"{'shown' if cfg[key] else 'hidden'}, " + (", ".join(
                f"{'online' if s.online else 'offline'} with {len(s.agents)}" for s in app.sources if s.app == name and s.there()) or "not found"))
              for name, key in settings.APPS.items()),
            ("Other computers", len(cfg["remotes"])),
            ("Home Assistant", "not set up" if not home else "connected" if home.online else "not connected"),
            ("Changed settings", ", ".join(f"{k}={report.safe(cfg[k])}" for k, v in DEFAULTS.items()
                                           if cfg[k] != v and k not in ("remotes", "home_assistant", "quick_prompts", "dial_serial")) or "none"),
        ], REPORT_LOG)
        REPORT_FILE.write_text(text, "utf-8")
        return text

    def open_report(self):
        if IS_MAC:
            plat_mac.open_path(REPORT_FILE)
        else:
            os.startfile(REPORT_FILE)

    def new_issue(self):
        webbrowser.open(ISSUES)

    def open_log(self):
        if IS_MAC:
            plat_mac.open_path(LOG_FILE)
        else:
            os.startfile(LOG_FILE)

    def open_folder(self):
        if IS_MAC:
            plat_mac.open_path(DATA)
        else:
            os.startfile(DATA)


# ---------------------------------------------------------------- Dial

class App:
    def __init__(self, cfg):
        self.cfg, self.voice = cfg, Voice(cfg)
        self.q = queue.Queue()
        poke = lambda: self.q.put(("refresh", None))
        local = [HerdrCore(poke), LocalHerdr(poke)]
        t3 = [T3Code(poke)]
        far = [RemoteHerdr(h, poke) for h in cfg["remotes"]]
        for source in local + far:
            source.enabled = lambda: self.cfg["local_herdr"]
        away = [T3Code(poke, h) for h in cfg["remotes"]]
        for source in t3 + away:
            source.enabled = lambda: self.cfg["t3_code"]
        own = [ClaudeCode(poke), Codex(poke)]
        for source, key in zip(own, [settings.APPS[s.app] for s in own]):
            source.enabled = lambda key=key: self.cfg[key]
        self.own_apps = local + t3 + own       # on this computer; they never depend on the others
        self.vault = Vault(DATA / "secrets.json")
        self.t3 = t3link.Client(self.vault)
        self.t3_links = T3Links(poke, self.t3, lambda: {s.at.env for s in away if s.online})
        self.t3_links.enabled = lambda: self.cfg["t3_code"] and self.t3.signed_in
        self.sources = local + t3 + own + away + [self.t3_links] + far
        self.state, self.text, self.until = "idle", "", 0
        self.pressed_at, self.recording, self.job = None, False, 0
        self.held_at = 0
        self.target = None
        self.link = None
        self.saved = json.loads(STATE_FILE.read_text("utf-8")) if STATE_FILE.exists() else {}
        # (host, pane) of the selection; None is this computer's window
        self.key = tuple(self.saved.get("selected") or ()) or None
        self.pressing = None       # the prompt or question a press began on
        self.slip, self.slip_at = 0, 0
        self.page, self.nudge = 0, False
        self.question, self.choice = None, 0
        self.was_blocked = None
        self.audio = PcAudio(cfg["microphone"], poke)
        ha = cfg["home_assistant"]
        self.home = Home(ha, lambda kind, value: self.q.put((kind, value)), SSH, NO_WINDOW,
                         lambda: self.vault.load("home_assistant")) if ha else None
        for key in ("pet", "sounds"):          # kept with the pairing key until 1.0
            if key in self.saved:
                self.cfg[key] = self.saved.pop(key)
        self.lesson, self.lesson_until, self.demo = None, 0, ("", 0)      # the setup guide's practice and light demo
        self.linked_at, self.answered = 0, False       # a board with other firmware links but never answers
        self.silent = ""           # the port of a board that hasn't answered yet, across reconnects
        self.fw = ""               # the dial's firmware version, once it has said so over USB
        self.boards, self.usb = [], threading.Lock()   # what is plugged in; held to open a port
        self.flashing, self.flash = False, {"percent": 0, "error": "", "now": ""}
        self.sensor = False        # whether the dial has the presence sensor
        self.limits, self.limit_at, self.limits_read = [], 0, 0
        self.window = None         # serves the page the app's window shows
        self.page_before = None
        self.used_at = 0           # when the dial or menu was last touched
        self.tray = None
        self.chimes = Chimes(cfg["quiet_hours"])
        self.before = {}           # every agent's last status
        self.cleared = set()       # agents marked done, off the dial until they work or ask again
        self.since = {}            # when that status began, if it was seen to begin
        self.sheet, self.actions = [], []      # a reply's pages, then what can be done
        # Auto-approve is never saved: a restart always turns it off.
        self.auto, self.trying, self.refused, self.approved = set(), set(), set(), {}
        self.leaving = None        # set to "quit" or "restart"
        self.running = False       # while the main loop is going
        self.reshow = False        # open the window again after a restart; only macOS needs telling

    # -- the tray menu; these run on the main loop
    def select(self, key):
        self.key, self.saved["selected"] = key, key
        self.save()
        self.show(AGENTS)

    def show(self, page):
        if self.state in ("listen", "think"):
            return
        self.set("idle")
        self.page, self.page_before, self.used_at = page, None, time.time()

    def brightness(self, percent):
        self.saved["brightness"] = percent
        self.save()

    # -- settings, for the window
    def setting(self, key):
        return settings.starts_with_windows() if key == "start_with_windows" else settings.read(self.cfg, key)

    def change(self, key, value):
        log.info("setting %s: %s", key, value)
        if key == "start_with_windows":
            settings.start_with_windows(value)
        else:
            new = settings.parts(key, value)
            self.cfg.update(new)
            save_config(new)
        if key == "chimes":
            self.chimes.hours = self.cfg["quiet_hours"]
        elif key == "microphone":
            self.audio.use(value)
        elif key == "whisper_model":
            self.voice.model = None        # the big one is a long download
            threading.Thread(target=self.voice.load, daemon=True).start()

    @property
    def installed(self):
        """The apps on this computer, looked up each time: one installed later is found without a restart."""
        return [s.app for s in self.own_apps if s.there()]

    def dial_state(self):
        """"ready", "waiting" for its first answer, "firmware" when it gives none, "flashing", or "" with no dial."""
        if self.flashing:
            return "flashing"
        if self.link and self.answered:
            return "ready"
        # The maker's firmware doesn't read what it is sent, so that link drops and comes back every few seconds.
        if not self.link and self.silent not in [port for _, port in self.boards]:
            return ""
        return "waiting" if time.time() - self.linked_at < ANSWER_DIAL_S else "firmware"

    def serve_window(self, first=False):
        """From the start and at the same address as last time, for a window that is still open."""
        self.window = connections.Window(Hooks(self), DATA / "window", self.saved.get("window", ""))
        if first:
            self.saved["setup"] = True       # until the guide is finished or skipped
        self.saved["window"] = self.window.address()
        self.save()

    def connect(self):
        """Open the window, or bring it forward."""
        self.window.open()

    def reset_dial(self):
        """Pulse the USB port's reset line, as the flashing tool does."""
        if self.link and self.link.kind == "USB":
            log.info("restarting the dial")
            port = self.link.port
            for level in (True, False):
                port.rts = level
                port.dtr = False       # Windows sends the RTS change only along with DTR
                time.sleep(0.2)

    def leave(self, restart=False):
        self.leaving = "restart" if restart else "quit"

    # -- the setup guide's practice
    def practice(self, on, again=False):
        """The guide asks again every few seconds, so practice ends by itself if its window closes."""
        if on and (again or not self.lesson):
            if self.state != "idle" or self.pressed_at:
                return
            self.lesson = Practice()
        self.lesson_until = time.time() + LESSON_S
        if not on:
            self.lesson, self.demo = None, ("", 0)

    # -- view
    def pages(self):
        lights = [LIGHTS] if self.home and self.home.light else []
        printing = [PRINT] if self.home and self.home.printer.visible else []
        limits = [USAGE] if self.read_limits() else []
        return [AGENTS, *printing, *limits, *lights, VOLUME]

    def read_limits(self):
        if time.time() - self.limits_read > 10:
            self.limits = t3code.limits() if self.cfg["t3_code"] and "T3 Code" in self.installed else []
            self.limits_read = time.time()
        return self.limits

    def warn_limits(self):
        """Say once when a plan limit is nearly used up, and again only after it has reset."""
        full, warned, now = self.cfg["usage_warning"], self.saved.get("warned", {}), time.time()
        for i, w in enumerate(self.read_limits()):
            if w["resets"] and w["resets"] <= now:
                continue             # an old reading
            name, resets = w["name"], w["resets"] or 0
            if not full or w["percent"] < full:
                if warned.pop(name, None) is not None:
                    self.saved["warned"] = warned
                    self.save()
            elif abs(warned.get(name, -1e9) - resets) > 3600:
                log.info("%s limit is %d%% used", name, w["percent"])
                self.saved["warned"] = warned = warned | {name: resets}
                self.save()
                self.nudge = True
                self.chime("limit")
                if self.state == "idle" and not self.was_blocked and not self.pressed_at \
                        and self.cfg["home_after_s"]:
                    self.page, self.limit_at, self.used_at = USAGE, i, now

    def usage_view(self):
        now = time.time()
        self.limit_at %= len(self.limits)
        w = self.limits[self.limit_at]
        others = [o for o in self.limits if o is not w]
        reset, percent = "", w["percent"]
        if w["resets"] and w["resets"] <= now:
            reset, percent = "Has reset since", -1
        elif w["resets"] and w["resets"] - now < 86400:
            reset = "Resets in " + duration(w["resets"] - now)
        elif w["resets"]:
            t = time.localtime(w["resets"])
            reset = f"Resets {time.strftime('%a', t)} {settings.clock(time.strftime('%H:%M', t))}"
        old = now - w["checked"]
        return {"us": [f"{w['name']} used", percent, reset, f"{others[0]['name']} {others[0]['percent']}%" if others else "",
                       f"{duration(old)} ago" if old > 900 else ""]}

    def home_view(self):
        if self.page == USAGE:
            return self.usage_view()
        if self.page == LIGHTS:
            h = self.home
            r_, g, b = h.rgb
            return {"li": {"ok": h.online, "on": h.on, "p": h.percent, "c": r_ << 16 | g << 8 | b}}
        if self.page == PRINT:
            view = self.home.printer.view()
            return {"pr": {k: ascii_text(v)[:60] if isinstance(v, str) else v for k, v in view.items()}}
        return {}

    def entries(self):
        out = [(s, a) for s in self.sources for a in s.agents if (s.host, a["pane"]) not in self.cleared]
        if len(out) > MAX_AGENTS:        # leave out idle ones first, without changing the order
            keep = sorted(range(len(out)), key=lambda i: "bwdiu".index(out[i][1]["status"]))[:MAX_AGENTS]
            out = [out[i] for i in sorted(keep)]
        return out + [(None, {"pane": "", "name": "Focused window", "status": "p"})]

    @staticmethod
    def key_of(entry):
        return (entry[0].host, entry[1]["pane"]) if entry[0] else None

    def index(self, entries):
        keys = [self.key_of(e) for e in entries]
        return keys.index(self.key) if self.key in keys else len(keys) - 1

    def frame(self):
        status, until = self.demo
        if time.time() < until:
            return self.real_frame() | {"a": [["Example", "This computer", status, 0, ""]], "sel": 0, "v": "idle", "txt": "", "pg": AGENTS,
                                        "di": 0, "dark": False, "dim": False}
        if self.lesson:
            return self.real_frame() | self.lesson.frame(time.time())
        return self.real_frame()

    def real_frame(self):
        es = self.entries()
        pages = self.pages()
        if self.page not in pages:
            self.page = AGENTS
        return {"a": [[ascii_text(a["name"])[:60], ascii_text(a.get("where") or (s.label if s else "This computer"))[:32], a["status"],
                       int(self.key_of((s, a)) in self.auto), self.info(s, a)]
                      for s, a in es],
                "pet": settings.STYLES.index(self.cfg["pet_style"]) + 1 if self.cfg["pet"] else 0, "sel": self.index(es), "v": self.state, "txt": ascii_text(self.text)[:400],
                "lvl": self.voice.level if self.state == "listen" else 0,
                "pg": self.page, "dots": len(pages), "di": pages.index(self.page), "vol": self.audio.volume, "vm": self.audio.muted, "mm": self.audio.mic_muted,
                "bl": self.saved.get("brightness", 60), "rot": self.cfg["rotation"],
                "dark": self.cfg["lights_off"] is True or self.night(), "dim": self.night(),
                "absent": self.cfg["sleep_after_absent_s"], **self.answer_view(), **self.home_view()}

    def night(self):
        return self.cfg["lights_off"] is not True and quiet(self.cfg["lights_off"])

    def info(self, source, agent):
        """Whether the microphone is muted, how long the agent has been working or waiting, and how full its context is."""
        parts, began = ["mic off"] if self.audio.mic_muted else [], None
        if source and agent["status"] in "wb":
            began = self.since.get(self.key_of((source, agent)))
            if agent["status"] == "w":
                began = agent.get("started") or began
        full = (agent.get("context") or 0) >= CONTEXT_FULL
        if began and not (parts and full):         # no room for all three
            parts.append(duration(time.time() - began))
        if full:
            parts.append(f"ctx {agent['context']}%")
        return "  ".join(parts)

    def answer_view(self):
        if self.state == "reply":
            n = self.choice - len(self.sheet)
            if n < 0:
                full = self.target[1].get("context")
                back = "< done   " if self.choice == 0 and self.actions[-1][0] == "Mark done" else ""
                return {"txt": ascii_text(self.sheet[self.choice]), "rp": f"{back}{self.choice + 1} of {len(self.sheet)}"
                        + (f"   ctx {full}%" if full is not None else "")}
            return {"opt": [ascii_text(self.actions[n][0])[:60]], "ci": 0,
                    **({"txt": ""} if self.sheet else {}), "rp": f"{n + 1} of {len(self.actions)}"}
        if self.state != "answer":
            return {}
        return {"opt": [ascii_text(label)[:60] for _, label in self.question.options] + ["Cancel"],
                "ci": self.choice, "clip": self.question.clipped}

    def save(self):
        STATE_FILE.write_text(json.dumps(self.saved, indent=2), "utf-8")

    def watch_blocked(self):
        """Nudge once when an agent starts waiting for a person."""
        now = {self.key_of((s, a)) for s in self.sources for a in s.agents if a["status"] == "b"}
        now = self.auto_approve(now)
        self.chime_finished()
        if self.was_blocked is not None and now - self.was_blocked:
            self.nudge = True
            self.chime("needs you")
            if self.state == "idle":
                if self.page != AGENTS:
                    self.page_before = self.page
                self.key, self.page = sorted(now - self.was_blocked)[0], AGENTS
        elif self.was_blocked and not now and self.page_before is not None:
            if self.page == AGENTS and self.state == "idle":
                self.page = self.page_before     # back to the print, once answered
            self.page_before = None
        self.was_blocked = now

    def chime(self, kind):
        if self.cfg["sounds"]:
            self.chimes.play(kind)

    def chime_finished(self):
        now = {(s.host, pane): status for s in self.sources for pane, status in s.states.items()}
        if any(status == "d" and self.before.get(key) == "w" for key, status in now.items()):
            self.chime("done")
        for key, status in now.items():
            if key in self.before and self.before[key] != status:
                self.since[key] = time.time()
        self.since = {k: t for k, t in self.since.items() if k in now}
        self.cleared = {k for k in self.cleared if now.get(k, "d") not in "wb"}
        self.before = now

    # -- auto-approve
    def set_auto(self, key, on):
        if on == (key in self.auto):
            return
        (self.auto.add if on else self.auto.discard)(key)
        self.refused.discard(key)
        log.info("auto-approve %s for %s %s", "ON" if on else "off", *key)
        self.watch_blocked()

    def auto_approve(self, blocked):
        """Start on prompts from auto-approved agents; returns those that need a person."""
        for key in [k for k in self.auto if not any(k[0] == s.host and k[1] in s.states for s in self.sources)]:
            self.set_auto(key, False)          # gone or unreachable: whatever returns has to ask again
        self.refused &= blocked
        for key in set(self.approved) - blocked - self.trying:
            del self.approved[key]
        for source in self.sources:
            for agent in source.agents:
                key = (source.host, agent["pane"])
                if source.keys and key in blocked & self.auto - self.trying - self.refused:
                    self.trying.add(key)
                    threading.Thread(target=self.try_approve, args=(source, agent, key), daemon=True).start()
        return blocked - self.trying

    def try_approve(self, source, agent, key):
        why = "something went wrong"
        try:
            time.sleep(0.5)                    # let the dialog finish drawing
            asked = source.question(key[1])
            option, why = approve.decide(asked)
            if option and asked == self.approved.get(key):
                option, why = None, "the last yes didn't work"
            if option and (source.question(key[1]) != asked or key not in self.auto):
                option, why = None, "it changed"
            if option:
                if source.answer(key[1], option):
                    self.approved[key], why = asked, ""
                    log.info("auto-approved for %s: %s", agent["name"], asked.full[:160])
                    time.sleep(2.5)            # until the new status arrives
                else:
                    why = f"{source.app} rejected the request"
        except Exception as e:
            log.error("auto-approve failed: %s", type(e).__name__)
        self.q.put(("auto", (key, why)))

    def auto_result(self, key, why):
        self.trying.discard(key)
        if why:
            log.info("auto-approve left one for you (%s)", why)
            self.refused.add(key)
        self.watch_blocked()

    # -- an agent's last reply, and what can be done with the agent
    def open_reply(self, text):
        self.sheet = reply.pages(ascii_text(text)) or ["No reply to show yet."]
        self.list_actions()
        self.set("reply", self.sheet[-1], ANSWER_S)

    def read_reply(self):
        source, agent = self.target
        self.set("think", "Reading reply")
        self.background(lambda: ("reply", source.reply(agent["pane"])))

    def list_actions(self):
        """What follows the reply. The knob goes round, so the last one is a click back from its first page."""
        source, agent = self.target
        self.actions = [("Quick prompts", self.pick_prompt)] if self.cfg["quick_prompts"] else []
        if source.keys and agent["status"] == "w":
            self.actions.append(("Stop agent", self.ask_stop))
        self.actions.append(("Close", lambda: self.set("idle")))
        if agent["status"] != "w":
            self.actions.append(("Mark done", self.mark_done))
        self.choice = 0

    def pick(self, text, choices):
        """A sheet to turn through, ending in Cancel."""
        self.sheet, self.actions, self.choice = [], [*choices, ("Cancel", lambda: self.set("idle"))], 0
        self.set("reply", text, ANSWER_S)

    def pick_prompt(self):
        source, agent = self.target
        self.pick(f"Send to {agent['name'][:60]}:" if source else "Type into the focused window:",
                  [(p, lambda p=p: self.quick(p)) for p in self.cfg["quick_prompts"]])

    def quick(self, prompt):
        self.text = prompt
        self.send()

    def model_choices(self, entry, now):
        """[(label, chosen, [(choice, action)])] for the model and the effort, where they can be changed."""
        if not now:
            return []
        source, agent = entry

        def change(slug, level, said):
            def go():
                if not source.configure(agent["pane"], now, slug, level):
                    return "failed", f"{source.app} rejected the request"
                log.info("%s now uses %s", agent["name"], said)
                return "sent", said
            return lambda: (self.set("think", "Changing"), self.background(go))
        slugs = list(now["models"])
        models = [(n, change(s, None, n)) for s in slugs for n in [t3code.short(now["models"][s]["name"])]]
        out = [(f"Model: {now['name']}", slugs.index(now["slug"]), models)]
        if now["effort"]:
            _, chosen, levels = now["effort"]
            label = dict(levels).get(chosen, str(chosen).capitalize())
            at = next((i for i, (v, _) in enumerate(levels) if v == chosen), 0)
            out.append((f"Effort: {label}", at,
                        [(text, change(now["slug"], v, f"{text} effort")) for v, text in levels]))
        return out

    def ask(self, text, label, yes):
        """A yes-or-no sheet that starts on Cancel."""
        self.sheet, self.actions, self.choice = [], [("Cancel", lambda: self.set("idle")), (label, yes)], 0
        self.set("reply", text, ANSWER_S)

    def mark_done(self):
        """Settle a T3 Code thread; anything else only leaves the dial."""
        (source, agent), key = self.target, self.key_of(self.target)
        if not source.thread:
            self.cleared.add(key)
            log.info("cleared from the dial: %s", self.where())
            self.set("sent", "Cleared from the dial", 2.5)
            return

        def go():
            try:
                self.t3.settle(*source.thread(agent["pane"]))
            except t3link.SignInNeeded:
                return "failed", "Connect T3 Code in the Agent Dial app first"
            except (RuntimeError, OSError) as e:
                log.warning("not settled: %s", str(e)[:150] or type(e).__name__)
                return "failed", "T3 Code rejected the request"
            until = time.time() + SETTLE_S
            while time.time() < until:           # it can stay open, such as after a failed turn
                if source.online and agent["pane"] not in source.states:
                    log.info("settled")
                    return "sent", "Settled"
                time.sleep(0.2)
            return "failed", "T3 Code didn't settle it"
        self.set("think", "Settling")
        self.background(go)

    def ask_stop(self):
        source, agent = self.target

        def yes():
            self.set("think", "Stopping")

            def go():
                if source.states.get(agent["pane"]) != "w":
                    return "failed", "Agent is no longer working"
                if not source.stop(agent["pane"]):
                    return "failed", f"{source.app} rejected the request"
                log.info("stop pressed for %s", agent["name"])
                return "sent", "Stop pressed"
            self.background(go)
        self.ask(f"Stop {agent['name'][:60]}? It will be interrupted in the middle of its work.", "Stop it", yes)

    def set(self, state, text="", ttl=0):
        if (state == "listen") != (self.state == "listen"):
            self.audio.talk(state == "listen", state == "listen" and self.voice.silent())
        self.state, self.text, self.until = state, text, time.time() + ttl if ttl else 0

    # -- input
    def turn(self, step):
        if self.state in ("listen", "think") or self.pressed_at:
            return               # a knob often turns a little while it is pressed
        if self.state == "confirm":
            now = time.time()
            self.slip = (self.slip if now - self.slip_at < 1 else 0) + step
            self.slip_at = now
            if abs(self.slip) < 2:
                return           # one click may be a slip, two are meant
            log.info("prompt cancelled by turning")
        if self.state == "answer":
            self.choice = (self.choice + step) % (len(self.question.options) + 1)
            self.until = time.time() + ANSWER_S
            return
        if self.state == "reply":
            self.choice = (self.choice + step) % (len(self.sheet) + len(self.actions))
            self.until = time.time() + ANSWER_S
            return
        if self.state != "idle":
            self.set("idle")     # turning cancels a pending prompt
            return
        if self.page == VOLUME:
            self.audio.turn(step * 2)
        elif self.page == LIGHTS:
            self.home.turn(step)
        elif self.page == USAGE:
            self.limit_at += step
        elif self.page == AGENTS:
            es = self.entries()
            self.key = self.key_of(es[(self.index(es) + step) % len(es)])
            self.saved["selected"] = self.key
            self.save()

    def swipe(self, step):
        if self.state in ("listen", "think"):
            return
        if self.state != "idle":
            if self.state == "confirm":
                log.info("prompt cancelled by swiping")
            self.set("idle")
        else:
            pages = self.pages()
            here = pages.index(self.page) if self.page in pages else 0
            self.page, self.page_before = pages[(here + step) % len(pages)], None

    def go_home(self, now):
        """Leave a page nobody has touched for a while. A print stays up, as it opens by itself."""
        after = self.cfg["home_after_s"]
        if after and self.page not in (AGENTS, PRINT) and self.state == "idle" and not self.pressed_at \
                and now - self.used_at > after:
            self.page, self.page_before = AGENTS, None

    def print_event(self, event):
        """Show a print when it starts; nudge when it stops for any reason."""
        log.info("print %s", event)
        self.nudge = self.nudge or event != "started"
        if self.state == "idle" and not self.was_blocked:
            self.page = PRINT

    def dismiss_print(self):
        if self.home.printer.status in ("finish", "failed"):
            self.home.printer.dismiss()

    def down(self):
        if self.state == "think":
            return
        if self.recording:
            self.voice.stop()    # the previous release was lost
        self.pressed_at = self.held_at = time.time()
        reading = self.state == "reply" and self.choice < len(self.sheet)      # may talk back to it
        if self.state in ("confirm", "answer", "reply") and not reading:
            # Here a press means yes, however long it lasts. It never records.
            self.pressing, self.recording = (self.state, self.text, self.page), False
            return
        es = self.entries()
        if not reading:
            self.target = es[self.index(es)]     # who it's for, even if the list changes meanwhile
        try:
            # Start at once so the first word isn't clipped; a click discards it.
            self.voice.start()
            self.recording = True
        except Exception as e:
            log.error("microphone failed: %s", e)
            self.recording = False

    def hold(self):
        """A finger resting on the screen. It can say yes like a press, but only the knob records."""
        reading = self.state == "reply" and self.choice < len(self.sheet)
        if self.state not in ("confirm", "answer", "reply") or reading:
            return
        self.down()
        if self.pressed_at:
            self.pressed_at -= HOLD_S

    def held(self):
        self.held_at = time.time()

    def up(self):
        if self.pressed_at is None:
            return
        held, self.pressed_at = time.time() - self.pressed_at, None
        if self.pressing:
            began, self.pressing = self.pressing, None
            if began == (self.state, self.text, self.page):
                self.click()
            return
        audio = self.voice.stop() if self.recording else None
        self.recording = False
        if held < HOLD_S:
            self.click()
        elif audio is None:
            self.set("error", "Microphone unavailable", 4)
        elif self.audio.mic_muted:
            self.set("error", "Microphone is muted", 3)
        else:
            log.info("recorded %.1f s for %s", held, self.where())
            self.set("think", "Transcribing" if self.voice.model else "Loading speech model")
            self.background(lambda: ("heard", self.voice.transcribe(audio)))

    def tap(self):
        """The middle of the screen: the same as a press."""
        if self.state != "think":      # not the second of two quick taps
            self.click()

    def click(self):
        if self.state == "confirm":
            self.send()
        elif self.state == "answer":
            self.answer()
        elif self.state == "reply":
            n = self.choice - len(self.sheet)
            if n >= 0:
                self.actions[n][1]()
            else:
                (source, agent), _ = self.target, self.set("idle")
                self.background(lambda: ("focused", source.call("focus", agent["pane"]).returncode))
        elif self.state == "idle" and self.page:
            {VOLUME: self.audio.toggle_speaker, LIGHTS: self.home and self.home.toggle,
             PRINT: self.dismiss_print}.get(self.page, lambda: None)()
        elif self.state == "idle":
            es = self.entries()
            source, agent = es[self.index(es)]
            if source and agent["status"] == "b":
                self.target = es[self.index(es)]
                self.set("think", "Reading question")
                self.background(lambda: ("question", source.question(agent["pane"])))
            elif source:
                self.target = es[self.index(es)]
                self.read_reply()
            elif self.cfg["quick_prompts"]:
                self.target = es[self.index(es)]
                self.pick_prompt()
        else:
            self.set("idle")

    def answer(self):
        if self.choice >= len(self.question.options):
            self.set("idle")
            return
        (source, agent), asked = self.target, self.question
        option = asked.options[self.choice]
        self.set("think", "Answering")

        def go():
            # The screen may have moved on; never answer a different question.
            if source.question(agent["pane"]) != asked:
                return "failed", "The question changed"
            ok = source.answer(agent["pane"], option)
            return ("sent", option[1]) if ok else ("failed", f"{source.app} rejected the request")
        self.background(go)

    def where(self):
        source, agent = self.target
        return f"{agent.get('where') or source.label}: {agent['name']}" if source else "the focused window"

    def background(self, fn):
        self.job += 1
        job = self.job

        def run():
            try:
                self.q.put(("job", (job, *fn())))
            except Exception as e:
                log.error("background task failed: %s", type(e).__name__)
                self.q.put(("job", (job, "failed", "Something went wrong")))
        threading.Thread(target=run, daemon=True).start()

    def send(self):
        (source, agent), text = self.target, self.text
        if source is None:
            ok = type_text(text)
            blocked = "macOS blocked typing" if IS_MAC else "Windows blocked typing"
            log.info("typed into the focused window, not submitted" if ok else blocked)
            self.set("sent" if ok else "error", "Typed, not submitted" if ok else blocked, 2.5)
            return
        self.set("think", "Sending")

        def go():
            r = source.call("prompt", agent["pane"], text)
            if r.returncode == 0:
                log.info("prompt sent to %s: %s", source.host, agent["name"])
                return "sent", "Typed, not submitted" if source.types else agent["name"]
            blob = (r.stdout + r.stderr).decode("utf-8", "replace")
            log.warning("prompt to %s failed: %s", source.host, blob.strip()[:300])
            return "failed", "Couldn't open the agent's window" if source.types else "Agent is waiting on a question" if "blocked" in blob else f"{source.app} rejected the request"
        self.background(go)

    def finish(self, job, kind, value):
        if kind == "focused":
            if value:
                self.set("error", value if isinstance(value, str) else "Couldn't open the agent", 4)
            return
        if job != self.job:
            return
        if kind == "heard":
            log.info("heard %d words", len(value.split()))
            if not value:
                self.set("error", "No speech detected", 2.5)
                return
            self.set("confirm", value, CONFIRM_S)
            if not self.cfg["confirm_before_send"]:
                self.send()
        elif kind == "question":
            if value is None:
                self.set("error", "Can't read the question. Answer it on the computer", 4)
                return
            # Start on Cancel, so a stray second press approves nothing.
            self.question, self.choice = value, len(value.options)
            self.set("answer", value.text, ANSWER_S)
        elif kind == "reply":
            self.open_reply(value)
        elif kind == "sent":
            self.set("sent", value, 2.5)
        else:
            self.set("error", value, 4)

    # -- link
    def reader(self, link):
        try:
            while self.link is link:
                for line in link.receive():
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(msg, dict):
                        self.q.put(("dial", msg))
        except OSError:
            self.q.put(("lost", link))

    def connector(self):
        """Keep a link up. The cable wins whenever it is plugged in."""
        while True:
            link, held = None, self.link
            try:
                with self.usb:
                    self.boards = boards()
                    if not self.flashing and (held is None or held.kind != "USB"):
                        name = find_port(self.cfg["dial_serial"])
                        if name:
                            link = UsbLink(name)
            except OSError:
                pass
            if not self.flashing and link is None and held is None and self.saved.get("key"):
                for host in filter(None, (self.saved.get("ip"), "agent-dial.local")):
                    try:
                        link = WifiLink(host, bytes.fromhex(self.saved["key"]))
                        break
                    except OSError:
                        continue
            if link:
                self.q.put(("linked", link))
                time.sleep(3)
            time.sleep(2)

    def control(self):
        """Lets `--wifi` reach the dial while this process holds the cable.

        A named pipe on Windows, a unix socket elsewhere."""
        key = self.saved.get("key")
        if not key:
            key = self.saved["key"] = secrets.token_hex(32)
            self.save()
        while True:
            try:
                if IS_MAC:
                    self._control_unix(bytes.fromhex(key))
                else:
                    with Listener(PIPE, "AF_PIPE", authkey=bytes.fromhex(key)) as server:
                        self._control(server)
            except Exception as e:
                log.warning("control pipe: %s", type(e).__name__)
                time.sleep(2)

    def _control(self, server):
        while True:
            with server.accept() as c:
                msg = json.loads(c.recv_bytes(4096))
                if msg.get("menu") or msg.get("quit") or msg.get("restart"):
                    if not msg.get("menu"):
                        self.q.put(("ui", lambda again=bool(msg.get("restart")): self.leave(again)))
                    elif self.tray:
                        self.q.put(("ui", self.connect))
                    c.send_bytes(b"ok")
                    continue
                self.q.put(("wifi", msg))
                c.send_bytes(b"ok" if self.link and self.link.kind == "USB" else b"no-usb")

    def _control_unix(self, key):
        import socketserver

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                data = self.request.recv(4096)
                try:
                    msg = json.loads(data)
                except ValueError:
                    return
                if msg.get("menu") or msg.get("quit") or msg.get("restart"):
                    if not msg.get("menu"):
                        self.app.q.put(("ui", lambda again=bool(msg.get("restart")): self.app.leave(again)))
                    elif self.app.tray:
                        self.app.q.put(("ui", self.app.connect))
                    self.request.sendall(b"ok")
                    return
                self.app.q.put(("wifi", msg))
                self.request.sendall(b"ok" if self.app.link and self.app.link.kind == "USB" else b"no-usb")

        Handler.app = self
        Path(PIPE).parent.mkdir(parents=True, exist_ok=True)
        if Path(PIPE).exists():
            Path(PIPE).unlink()
        server = socketserver.UnixStreamServer(PIPE, Handler)
        server.authkey = key
        server.serve_forever()       # must block: control() calls this in a loop

    def adopt(self, link):
        if self.flashing:                # opened just before
            link.close()
            return
        if self.link:
            self.drop()
        self.fw = ""
        self.link = link
        if link.where != self.silent:
            self.silent, self.linked_at = link.where, time.time()
            log.info("dial connected over %s (%s)", link.kind, link.where)
        self.answered = link.kind != "USB"        # over Wi-Fi, only a paired dial connects at all
        if self.answered:
            self.silent = ""
        threading.Thread(target=self.reader, args=(link,), daemon=True).start()

    def drop(self):
        link, self.link, self.fw = self.link, None, ""
        if link:
            if self.answered:
                log.info("dial disconnected")
            try:
                link.close()
            except Exception:
                pass
        if self.recording:
            self.voice.stop()
            self.recording, self.pressed_at = False, None
            self.set("idle")

    def from_dial(self, msg):
        self.answered, self.silent = True, ""
        if m := re.fullmatch(r"agent-dial (\d+\.\d+)", str(msg.get("fw", ""))):
            self.fw = m[1]
        handler = {"cw": lambda: self.turn(1), "ccw": lambda: self.turn(-1), "down": self.down, "up": self.up,
                   "held": self.held, "hold": self.hold, "click": self.tap,
                   "next": lambda: self.swipe(1), "prev": lambda: self.swipe(-1)}.get(msg.get("e"))
        if self.lesson and handler or self.lesson and msg.get("e") == "held":
            self.used_at = time.time()
            self.lesson.event(msg["e"], self.used_at)
            if msg["e"] != "held":
                log.info("practice: %s", msg["e"])
        elif handler:
            self.used_at = time.time()
            handler()
        elif msg.get("e") == "stat":
            self.sensor = bool(msg.get("radar"))
            if msg.get("ip") and msg["ip"] != self.saved.get("ip"):
                self.saved["ip"] = msg["ip"]
                self.save()
                log.info("dial is on Wi-Fi at %s", msg["ip"])
        else:
            log.info("dial: %s", msg)

    def run(self):
        for s in self.sources:
            s.start()
        self.audio.start()
        if self.home:
            self.home.start()
        for job in (self.voice.load, self.connector, self.control):
            threading.Thread(target=job, daemon=True).start()
        last, sent_at, asked = None, 0, 0
        while not self.leaving or self.flashing:         # stopping halfway would leave the dial without firmware
            try:
                kind, value = self.q.get(timeout=0.05)
            except queue.Empty:
                kind = value = None
            if kind == "dial":
                self.from_dial(value)
            elif kind == "job":
                self.finish(*value)
            elif kind == "refresh":
                self.watch_blocked()
            elif kind == "auto":
                self.auto_result(*value)
            elif kind == "print":
                self.print_event(value)
            elif kind == "ui":
                try:
                    value()
                except OSError as e:
                    log.warning("menu action failed: %s", e)
            if self.tray:
                self.tray.refresh()
            if kind == "linked":
                self.adopt(value)
                last = None
            elif kind == "lost" and value is self.link:
                self.drop()

            now = time.time()
            if self.pressed_at and self.recording and now - self.pressed_at >= HOLD_S and self.state != "listen":
                self.set("listen")
            if self.pressed_at and (now - self.pressed_at > MAX_RECORD_S or now - self.held_at > HELD_TIMEOUT_S):
                if self.pressing:        # the release was lost, so it is not a yes
                    self.pressing = self.pressed_at = None
                else:
                    self.up()
            if self.until and now > self.until:
                if self.state == "confirm":
                    log.info("prompt timed out without a press")
                self.set("idle")
            if self.lesson and now > self.lesson_until:
                self.practice(False)
            self.go_home(now)
            self.warn_limits()
            if self.link is None:
                continue
            frame = self.frame()
            if self.nudge:
                frame["nudge"], self.nudge = True, False
            try:
                if kind == "wifi" and self.link.kind == "USB":
                    self.link.send(json.dumps({"wifi": value}))
                if self.link.kind == "USB" and now - asked > 10:
                    self.link.send('{"q":"stat"}')       # learns the Wi-Fi address
                    asked = now
                if frame != last or now - sent_at > 2:
                    self.link.send(json.dumps(frame))
                    frame.pop("nudge", None)
                    last, sent_at = frame, now
            except OSError:
                self.drop()


def pair_wifi():
    """Ask for the network here, hand it to the running app, store it only on the dial."""
    saved = json.loads(STATE_FILE.read_text("utf-8")) if STATE_FILE.exists() else {}
    if not saved.get("key"):
        sys.exit("Start Agent Dial first, with the dial connected by USB.")
    print("The dial supports 2.4 GHz networks only. Leave the name empty to forget Wi-Fi.")
    ssid = input("Wi-Fi name: ").strip()
    password = getpass.getpass("Wi-Fi password (not shown): ") if ssid else ""
    try:
        if IS_MAC:
            import socket
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
                c.settimeout(5)
                c.connect(PIPE)
                c.sendall(json.dumps({"ssid": ssid, "pass": password, "key": saved["key"]}).encode())
                reply = c.recv(100)
        else:
            with Client(PIPE, "AF_PIPE", authkey=bytes.fromhex(saved["key"])) as c:
                c.send_bytes(json.dumps({"ssid": ssid, "pass": password, "key": saved["key"]}).encode())
                reply = c.recv_bytes(100)
    except OSError:
        sys.exit("Agent Dial isn't running. Start it, then try again.")
    if reply != b"ok":
        sys.exit("Connect the dial by USB to change its Wi-Fi settings.")
    print("Sent. Unplug USB to check: the Agent Dial window should say Connected over Wi-Fi."
          if ssid else "Wi-Fi forgotten.")


def load_config():
    DATA.mkdir(parents=True, exist_ok=True)
    for file in (CONFIG_FILE, STATE_FILE):       # from the project folder, the first time
        if not FROZEN and not file.exists() and (ROOT / file.name).exists():
            shutil.copy(ROOT / file.name, file)
    cfg = dict(DEFAULTS)
    if CONFIG_FILE.exists():
        try:
            cfg.update(json.loads(CONFIG_FILE.read_text("utf-8-sig")))
        except ValueError as e:
            sys.exit(f"{CONFIG_FILE} can't be read: {e}")
    for h in cfg["remotes"]:
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", h):
            sys.exit(f"config.json: {h!r} is not a valid SSH host name")
    return cfg


def save_config(changes):
    now = json.loads(CONFIG_FILE.read_text("utf-8-sig")) if CONFIG_FILE.exists() else {}
    fresh = CONFIG_FILE.with_suffix(".new")
    fresh.write_text(json.dumps(now | changes, indent=2), "utf-8")
    fresh.replace(CONFIG_FILE)


def held(wait=0):
    """Whether a copy is running, as shown by the one-copy lock.

    The opposite of only_copy: it tries the lock and lets go at once, never keeping it. With
    `wait`, it waits for a running copy to let go, up to that many seconds."""
    start = time.time()
    while True:
        running = not plat_mac.lock_free() if IS_MAC else _windows_held()
        if not running or time.time() - start >= wait:
            return running
        time.sleep(0.2)


def _windows_held():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel.CreateMutexW(None, False, "Local\\agent-dial")
    running = ctypes.get_last_error() == 183      # ERROR_ALREADY_EXISTS
    if handle:
        kernel.CloseHandle(ctypes.c_void_p(handle))
    return running


def only_copy(wait=0):
    """Hold a system-wide lock, since two copies would fight over the dial."""
    if IS_MAC:
        return plat_mac.only_copy(wait)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    until = time.time() + wait
    while True:
        handle = kernel.CreateMutexW(None, False, "Local\\agent-dial")
        if handle and ctypes.get_last_error() != 183:      # ERROR_ALREADY_EXISTS
            return True
        kernel.CloseHandle(ctypes.c_void_p(handle))
        if time.time() >= until:
            return False
        time.sleep(0.2)


def tell_running(message):
    """Ask the copy that is running to open its window, or to quit."""
    saved = json.loads(STATE_FILE.read_text("utf-8")) if STATE_FILE.exists() else {}
    if not IS_MAC:
        ctypes.windll.user32.AllowSetForegroundWindow(-1)      # let its window take focus
    try:
        if IS_MAC:
            import socket
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
                c.settimeout(3)
                c.connect(PIPE)
                c.sendall(json.dumps(message).encode())
                c.recv(100)
        else:
            with Client(PIPE, "AF_PIPE", authkey=bytes.fromhex(saved.get("key", ""))) as c:
                c.send_bytes(json.dumps(message).encode())
                c.recv_bytes(100)
    except (OSError, ValueError, EOFError):
        pass


def watch_leaving(app, stop):
    """Close everything once the app's loop has ended, then leave AppKit's loop.

    Quit, Restart and Ctrl+C only set app.leaving, and AppKit runs the main thread, so this is
    what turns that into the app actually stopping. It also fires if the app dies on an error.
    `stop` is the cleanup that used to follow app.run(); it runs here, and ending the process
    lets go of the one-copy lock, which is how `--quit` knows it worked."""
    while not app.leaving:
        time.sleep(0.1)
        if not app.running and not app.leaving:      # not over a restart
            app.leave()         # the app's loop ended by itself: treat it as a quit
    while app.flashing:         # stopping halfway would leave the dial without firmware
        time.sleep(0.1)
    try:
        stop(app)
    except Exception:
        log.exception("cleanup failed")
    os._exit(0)


def stop_app(app):
    """Let go of everything the app holds. Runs on whichever thread ends the app."""
    if app.window:
        app.window.close()
    app.drop()
    app.audio.close()
    app.tray.stop()
    log.info("stopped" if app.leaving != "restart" else "restarting")
    if app.leaving == "restart":
        if IS_MAC:
            plat_mac.release()      # the new copy has to take the lock before this one dies
            # Its output goes to the same log, so a restart that fails can be seen afterwards.
            try:
                log_file = open(logging.getLogger("agent-dial").handlers[0].baseFilename, "ab")
            except (IndexError, OSError):
                log_file = subprocess.DEVNULL
            # Frozen, the script is inside the bundle and sys.executable is the app itself,
            # which starts a whole new copy rather than passing --wait to a second one.
            again = [sys.executable] if FROZEN else [sys.executable, str(ROOT / "bridge/agent_dial.py")]
            plat_mac.spawn([*again, "--wait", *([] if app.reshow else ["--login"])], stdout=log_file, stderr=subprocess.STDOUT)
        else:
            me = [sys.executable] if FROZEN else [str(Path(sys.executable).with_name("pythonw.exe")), __file__]
            subprocess.Popen([*me, "--wait"], creationflags=NO_WINDOW, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
    time.sleep(0.3)      # let the icon go


def fix_path():
    """Opened from Finder, a Mac app starts with only the system's PATH, so user tools like
    `claude` and `t3` are missing. Add the usual user folders if they are not in it yet."""
    if not IS_MAC:
        return
    known = os.environ.get("PATH", "").split(os.pathsep)
    for extra in (str(Path.home() / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin"):
        if extra not in known:
            os.environ["PATH"] = os.pathsep.join(filter(None, [os.environ.get("PATH", ""), extra]))
            known = os.environ["PATH"].split(os.pathsep)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="log what works and exit")
    ap.add_argument("--wifi", action="store_true", help="put the dial on Wi-Fi")
    ap.add_argument("--wait", action="store_true", help=argparse.SUPPRESS)      # used by a restart
    ap.add_argument("--login", action="store_true", help=argparse.SUPPRESS)     # macOS: start without the window
    ap.add_argument("--open", action="store_true", help="also open the window, as the installer does")
    ap.add_argument("--restart", action="store_true", help="restart the running copy")
    ap.add_argument("--quit", action="store_true", help="stop the running copy")
    args = ap.parse_args()
    fix_path()
    if args.wifi:
        pair_wifi()
        return
    if args.restart:
        tell_running({"restart": True})
        return
    if args.quit:              # used by the installer
        # only_copy takes the lock, so it cannot be used to ask whether a copy is running.
        if not held():
            return                  # nothing was running, so there was nothing to quit
        tell_running({"quit": True})
        if not held(10):            # it lets go of the lock as it closes everything
            return
        if sys.stderr:
            print("Agent Dial is still running and did not quit.", file=sys.stderr)
        return 1
    if not args.check and not only_copy(15 if args.wait else 0):
        tell_running({"menu": True})
        if sys.stderr:
            print(f"Agent Dial is already running; see its ring icon in the {'menu bar' if IS_MAC else 'system tray'}.", file=sys.stderr)
        return
    DATA.mkdir(parents=True, exist_ok=True)
    report.KNOWN.update(DEFAULTS, connections.ACTIONS)
    handlers = [logging.FileHandler(LOG_FILE, encoding="utf-8")]
    if sys.stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=handlers)
    logging.getLogger().addHandler(report.handler(REPORT_LOG))
    log.info("starting")
    logging.getLogger("faster_whisper").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)      # what the Hugging Face library calls it now
    first = not CONFIG_FILE.exists()
    try:
        app = App(load_config())
    except SystemExit as e:
        if not sys.stderr:         # no window to print to
            if IS_MAC:
                plat_mac.message_box(str(e))
            else:
                ctypes.windll.user32.MessageBoxW(None, str(e), "Agent Dial", 0x10)
        raise
    if args.check:
        for s in app.sources:
            s.start()
        time.sleep(8)
        log.info("check: dial %s", find_port(app.cfg["dial_serial"]))
        for s in app.sources:
            log.info("check: %s %s %s, %d agents", s.app, s.host, "online" if s.online else "offline", len(s.agents))
        log.info("check: settings %s", [label for _, label, _ in settings.listing(app)])
        app.voice.transcribe(np.random.default_rng(1).normal(0, 0.05, RATE).astype("float32"))
        log.info("check: speech works")
        return
    if not IS_MAC:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))      # a sharp menu
    app.serve_window(first)
    app.tray = Tray(app, PAGE_NAMES)
    app.tray.start()
    if IS_MAC:
        import window_mac
        window_mac.start(app.window.url(), lambda: app.flashing)
    if first:                # nothing set up yet: show how
        save_config({})
    if first or IS_MAC and not args.login:
        app.connect()
    elif args.open:          # a window left open from before the update needs a moment to come back, and is then used again
        threading.Timer(2, app.connect).start()

    if IS_MAC:
        # AppKit must have the main thread: with the app's loop there, the icon never draws
        # and no click ever arrives. So the app runs on its own thread and AppKit here.
        signal.signal(signal.SIGINT, lambda *_: app.leave())
        def bridge():
            try:
                app.run()
            except Exception:
                log.exception("stopped by an error")
            finally:
                app.running = False
        app.running = True      # before the watcher looks, or a slow start is taken for the end
        threading.Thread(target=bridge, daemon=True, name="bridge").start()
        # Quit, Restart and Ctrl+C only set app.leaving. When it is set, clean up and leave.
        threading.Thread(target=watch_leaving, args=(app, stop_app), daemon=True, name="watch").start()
        try:
            NSApp.run()
        except KeyboardInterrupt:
            app.leave()
        return          # watch_leaving closes everything and ends the process
    try:
        app.run()
    except KeyboardInterrupt:
        pass
    except Exception:
        log.exception("stopped by an error")
    stop_app(app)
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
