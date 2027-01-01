"""Home Assistant: one light and one Bambu printer.

The access token comes from 1Password or this computer's encrypted store, and is only ever held in memory.
"""
import http.client
import json
import logging
import queue
import shlex
import shutil
import subprocess
import threading
import time
from datetime import datetime
from urllib.parse import urlsplit

log = logging.getLogger("agent-dial")

ACTIVE = {"init", "prepare", "slicing", "running", "pause"}
ENDED = {"finish", "failed"}
FIELDS = ("print_status", "current_stage", "print_progress", "remaining_time", "end_time", "current_layer",
          "total_layer_count", "nozzle_temperature", "bed_temperature", "task_name")
KEEP_ENDED_S = 1800


def number(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def words(stage):
    s = (stage or "").removeprefix("paused_").replace("_", " ").strip()
    return s[:1].upper() + s[1:]


class Printer:
    """Follows one print from start to finish."""

    def __init__(self):
        self.status, self.data, self.offline = None, {}, False
        self.ended_at = 0

    def update(self, data):
        """Returns "started", "paused", "ended" or None."""
        status, before = data.get("print_status"), self.status
        self.offline = status not in ACTIVE | ENDED | {"idle"}
        if self.offline:            # a dropout isn't the end of a print
            return None
        self.status, self.data = status, data
        if before is None:          # just connected: show a print, not an old result
            return "started" if status in ACTIVE else None
        if status == before:
            return None
        if status in ENDED and before in ACTIVE:
            self.ended_at = time.time()
            return "ended"
        if status == "pause":
            return "paused"
        return "started" if status in ACTIVE and before not in ACTIVE else None

    def lost(self):
        self.offline = True

    def dismiss(self):
        self.ended_at = 0

    @property
    def visible(self):
        return self.status in ACTIVE or (self.status in ENDED and time.time() - self.ended_at < KEEP_ENDED_S)

    def view(self):
        d = self.data
        percent = int(number(d.get("print_progress")) or 0)
        name = (d.get("task_name") or "Print").rsplit(".", 1)[0] or "Print"
        out = {"n": name, "p": max(0, min(100, percent)), "s": {"pause": "p", "finish": "f", "failed": "f"}.get(self.status, "r"), "a": "", "b": "", "c": ""}
        if self.offline:
            return out | {"s": "o", "a": "Printer offline"}
        if self.status == "finish":
            return out | {"p": 100, "a": "Finished", "c": "Press to dismiss"}
        if self.status == "failed":
            return out | {"a": "Print failed", "c": "Press to dismiss"}
        stage = d.get("current_stage")
        hours = number(d.get("remaining_time"))
        if self.status == "pause":
            reason = words(stage) if (stage or "").startswith("paused_") and stage != "paused_user" else ""
            out["a"] = f"Paused: {reason}" if reason else "Paused"
        elif self.status == "running" and stage in ("printing", "idle", None) and hours:
            minutes = round(hours * 60)
            out["a"] = f"{minutes // 60}h {minutes % 60:02d}m left" if minutes >= 60 else f"{minutes} min left"
            try:
                end = datetime.fromisoformat(d["end_time"]).astimezone()
                out["c"] = "Done at " + end.strftime("%I:%M %p").lstrip("0")
            except (KeyError, TypeError, ValueError):
                pass
        else:
            out["a"] = words(stage) if stage not in (None, "idle", "unknown") else "Preparing"
        layer, total = number(d.get("current_layer")), number(d.get("total_layer_count"))
        nozzle, bed = number(d.get("nozzle_temperature")), number(d.get("bed_temperature"))
        parts = [f"Layer {layer:.0f}/{total:.0f}"] if layer is not None and total else []
        if nozzle is not None and bed is not None:
            parts.append(f"{nozzle:.0f}/{bed:.0f} C")
        out["b"] = "   ".join(parts)
        return out


def choices(cfg, kept, ssh, flags=0):
    """Try the address and token. Returns ([(light, name)], [(printer prefix, name)]) to pick from."""
    home = Home(cfg, None, ssh, flags, kept)
    home.token = home.read_token()
    try:
        found = json.loads(home.post("template", {"template": CHOICES}))
    except RuntimeError as e:
        raise RuntimeError("Home Assistant rejected the token." if "401" in str(e) else str(e)) from None
    except (OSError, http.client.HTTPException, ValueError):
        raise RuntimeError("Can't reach Home Assistant at that address.") from None
    end = "_print_status"
    return ([tuple(x) for x in found["lights"]],
            [(id_.removeprefix("sensor.").removesuffix(end), name.removesuffix(" Print Status"))
             for id_, name in found["sensors"] if id_.endswith(end)])


CHOICES = """{% set out = namespace(lights=[], sensors=[]) %}
{% for s in states.light %}{% set out.lights = out.lights + [[s.entity_id, s.name]] %}{% endfor %}
{% for s in states.sensor if s.entity_id.endswith('_print_status') %}{% set out.sensors = out.sensors + [[s.entity_id, s.name]] %}{% endfor %}
{{ {'lights': out.lights, 'sensors': out.sensors} | to_json }}"""


class Home(threading.Thread):
    def __init__(self, cfg, notify, ssh, flags=0, kept=lambda: None):       # kept: reads the token stored on this computer
        super().__init__(daemon=True, name="home-assistant")
        self.cfg, self.notify, self.ssh, self.flags = cfg, notify, ssh, flags
        self.light = cfg.get("light", "")
        self.online, self.on, self.percent, self.rgb = False, False, 0, (255, 209, 102)
        self.printer = Printer()
        self.jobs = queue.Queue()
        self.touched, self.pending = 0, None
        self.token, self.conn, self.kept = None, None, kept
        prefix = "sensor." + cfg.get("printer", "") + "_"
        wanted = {f: prefix + f for f in FIELDS} if cfg.get("printer") else {}
        pairs = ", ".join(f"'{k}': states('{v}')" for k, v in wanted.items())
        light = (f"'on': states('{self.light}'), 'bri': state_attr('{self.light}', 'brightness'), "
                 f"'rgb': state_attr('{self.light}', 'rgb_color')") if self.light else ""
        self.template = "{{ {'light': {%s}, 'printer': {%s}} | to_json }}" % (light, pairs)

    # -- called from the app
    def turn(self, step):
        if not self.online:
            return
        base = self.percent if self.on else 0
        self.set(min(100, max(1, (base // 5 + step) * 5)))

    def set(self, percent):
        if not self.online:
            return
        self.percent = percent
        self.on, self.touched = True, time.time()
        self.pending = self.percent
        self.jobs.put(None)

    def toggle(self):
        if not self.online:
            return
        self.on, self.touched, self.pending = not self.on, time.time(), None
        if self.on and self.percent:    # the lights don't reliably return to their old level
            self.pending = self.percent
            self.jobs.put(None)
        else:
            self.jobs.put("turn_on" if self.on else "turn_off")

    # -- worker
    def read_token(self):
        if not self.cfg.get("token_item"):
            token = self.kept()
            if not token:
                raise RuntimeError("No Home Assistant token. Add it on the Apps page.")
            return token
        if not self.cfg.get("token_host"):       # on this computer; 1Password may ask for approval first
            op = shutil.which("op")
            if not op:
                raise RuntimeError("The 1Password CLI isn't installed on this computer.")
            return self.from_op([op, "item", "get", self.cfg["token_item"], "--vault", self.cfg["token_vault"],
                                 "--fields", "credential", "--reveal"], 90)
        cmd = ('PATH="$HOME/.local/bin:$PATH"; op item get ' + shlex.quote(self.cfg["token_item"]) +
               " --vault " + shlex.quote(self.cfg["token_vault"]) + " --fields credential --reveal")
        return self.from_op(self.ssh + ["-n", self.cfg["token_host"], cmd], 45)

    def from_op(self, command, wait):
        r = subprocess.run(command, capture_output=True, timeout=wait, stdin=subprocess.DEVNULL, creationflags=self.flags)
        token = r.stdout.decode().strip()
        if r.returncode or not token.isprintable() or " " in token or not token:
            raise RuntimeError("Can't read the token from 1Password. Check that the CLI is signed in and that the vault and item are correct.")
        return token

    def post(self, path, body):
        if self.conn is None:
            u = urlsplit(self.cfg["url"])
            kind = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
            self.conn = kind(u.hostname, u.port, timeout=8)
        try:
            self.conn.request("POST", "/api/" + path, json.dumps(body),
                              {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"})
            r = self.conn.getresponse()
            data = r.read()
        except Exception:
            self.conn.close()
            self.conn = None
            raise
        if r.status == 401:
            self.token = None
        if r.status >= 300:
            raise RuntimeError(f"Home Assistant returned error {r.status}")
        return data

    def act(self, job):
        if job:
            self.post("services/light/" + job, {"entity_id": self.light})
        elif self.pending is not None:      # several quick turns become one call
            level, self.pending = self.pending, None
            self.post("services/light/turn_on", {"entity_id": self.light, "brightness_pct": level})
            time.sleep(0.15)
        self.touched = time.time()

    def poll(self):
        state = json.loads(self.post("template", {"template": self.template}))
        light = state["light"]
        if self.light and time.time() - self.touched > 2 and self.jobs.empty():
            self.on = light["on"] == "on"
            if self.on:
                self.percent = max(1, round((light["bri"] or 255) / 2.55))
                self.rgb = tuple(light["rgb"] or self.rgb)
        if state["printer"]:
            event = self.printer.update(state["printer"])
            if event:
                self.notify("print", event)

    def run(self):
        polled, wait = 0, 5
        while True:
            try:
                if not self.token:
                    self.token = self.read_token()
                try:
                    self.act(self.jobs.get(timeout=0.5))
                except queue.Empty:
                    pass
                if time.time() - polled > 2:
                    self.poll()
                    polled = time.time()
                if not self.online:
                    log.info("Home Assistant connected")
                self.online, wait = True, 5
                self.notify("refresh", None)
            except Exception as e:
                if self.online or wait == 5:
                    log.warning("Home Assistant: %s", e if isinstance(e, RuntimeError) else type(e).__name__)
                self.online = False
                self.printer.lost()
                self.notify("refresh", None)
                time.sleep(wait)
                wait = min(120, wait * 2)
