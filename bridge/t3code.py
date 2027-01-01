"""T3 Code threads, on this computer (HERE) or on another machine over SSH (There).

Status is read from T3 Code's own database, read-only; prompts and answers go
through its `t3` command. The database layout is not a public interface, so an
update can change it: the threads then drop off the dial and the log says why.
"""
import base64
import json
import os
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import threading
from contextlib import closing
from datetime import datetime
from pathlib import Path

from question import MAX_TEXT, Question

HOME = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3")
DATA = HOME / "userdata"
MAX_THREADS = 8
ACTIVE = ("queued", "preparing", "starting", "running", "waiting")

THREADS = """
SELECT t.thread_id, t.title, t.created_at, t.updated_at, p.workspace_root,
  json_extract(t.payload_json, '$.lastVisitedAt'),
  (SELECT status FROM orchestration_v2_projection_runs r WHERE r.thread_id = t.thread_id
     ORDER BY ordinal DESC LIMIT 1),
  (SELECT max(completed_at) FROM orchestration_v2_projection_runs r WHERE r.thread_id = t.thread_id),
  EXISTS (SELECT 1 FROM orchestration_v2_projection_runs r WHERE r.thread_id = t.thread_id
     AND r.status IN ('queued','preparing','starting','running','waiting')),
  EXISTS (SELECT 1 FROM orchestration_v2_projection_runtime_requests q WHERE q.thread_id = t.thread_id
     AND q.status = 'pending'),
  (SELECT requested_at FROM orchestration_v2_projection_runs r WHERE r.thread_id = t.thread_id
     ORDER BY ordinal DESC LIMIT 1),
  (SELECT json_extract(payload_json, '$.contextUsage') FROM orchestration_v2_projection_provider_threads c
     WHERE c.thread_id = t.thread_id AND json_extract(payload_json, '$.contextUsage.maxTokens') > 0
     ORDER BY c.updated_at DESC LIMIT 1)
FROM orchestration_v2_projection_threads t JOIN projection_projects p ON p.project_id = t.project_id
WHERE t.archived_at IS NULL AND t.deleted_at IS NULL AND p.archived_at IS NULL AND p.deleted_at IS NULL
  AND coalesce(json_extract(t.payload_json, '$.settledOverride'), '') <> 'settled'
  AND coalesce(json_extract(t.payload_json, '$.lineage.relationshipToParent'), '') <> 'subagent'
  AND coalesce(julianday(json_extract(t.payload_json, '$.snoozedUntil')), 0) <= julianday('now')
"""


def installed():
    return (DATA / "statev2.sqlite").exists()


def running():
    """The database outlives the app, so ask the port it says it is on."""
    try:
        port = json.loads((DATA / "server-runtime.json").read_text("utf-8"))["port"]
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except (OSError, ValueError, KeyError):
        return False


class Here:
    """This computer's T3 Code: what the rest of this file needs from a machine."""
    running = staticmethod(running)

    env = None                    # which environment this is; only needed for other machines

    def query(self, sql, args=()):
        db = sqlite3.connect((DATA / "statev2.sqlite").as_uri() + "?mode=ro", uri=True, timeout=2)
        with closing(db):
            return db.execute(sql, args).fetchall()

    def cache(self, provider):
        """A provider's details as T3 Code keeps them, the list its own picker shows; None if there are none."""
        file = HOME / "caches" / f"{provider}.json"
        return file.read_text("utf-8") if file.exists() else None

    def command(self, args, text=None, timeout=30, flags=0):
        return command(args, text, timeout, flags)


# Runs on the other machine: answers one JSON request per line, and only ever reads.
HELPER = """
import json, os, socket, sqlite3, sys
home = os.environ.get("T3CODE_HOME") or os.path.expanduser("~/.t3")
def answer(q):
    if "sql" in q:
        db = sqlite3.connect("file:" + home + "/userdata/statev2.sqlite?mode=ro", uri=True, timeout=2)
        try:
            return db.execute(q["sql"], q["args"]).fetchall()
        finally:
            db.close()
    if "cache" in q:
        file = home + "/caches/" + q["cache"] + ".json"
        return open(file, encoding="utf-8").read() if os.path.exists(file) else None
    try:
        port = json.load(open(home + "/userdata/server-runtime.json"))["port"]
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return open(home + "/userdata/environment-id").read().strip() or "unknown"
    except (OSError, ValueError, KeyError):
        return False
for line in sys.stdin:
    try:
        out = {"is": answer(json.loads(line))}
    except Exception as e:
        out = {"error": type(e).__name__ + ": " + str(e)}
    print(json.dumps(out), flush=True)
"""


class There:
    """T3 Code on another machine. One SSH connection stays open for reading; each command uses its own."""

    def __init__(self, ssh, path, flags=0):          # ssh: the command up to the host; path: sets PATH there
        self.ssh, self.path, self.flags = ssh, path, flags
        self.helper, self.lock, self.env = None, threading.Lock(), None

    def ask(self, request):
        with self.lock:
            if self.helper is None:
                code = base64.b64encode(HELPER.encode()).decode()
                self.helper = subprocess.Popen(
                    [*self.ssh, f"exec python3 -c \"import base64; exec(base64.b64decode('{code}'))\""],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=self.flags)
            try:
                self.helper.stdin.write(json.dumps(request).encode() + b"\n")
                self.helper.stdin.flush()
                line = self.helper.stdout.readline()     # ends when SSH notices the machine has gone
                if not line:
                    raise ConnectionError("connection lost")
            except OSError:
                self.helper.kill()
                self.helper = None
                raise
        out = json.loads(line)
        if "error" in out:
            raise sqlite3.Error(out["error"])
        return out["is"]

    def running(self):
        self.env = self.ask({}) or None
        return bool(self.env)

    def query(self, sql, args=()):
        return self.ask({"sql": sql, "args": list(args)})

    def cache(self, provider):
        return self.ask({"cache": provider})

    def command(self, args, text=None, timeout=30, flags=0):
        # The text travels on stdin, so the shell there never sees it.
        return subprocess.run([*self.ssh, self.path + shlex.join(["t3", *args])], input=(text or "").encode(),
                              capture_output=True, timeout=timeout, creationflags=flags)


HERE = Here()


def status(last, ended, visited, active, asking):
    if asking:
        return "b"
    if active:
        return "w"
    # Like T3 Code's own unread mark: finished since you last opened it.
    if ended and ended > (visited or ""):
        return {"completed": "d", "failed": "b"}.get(last, "i")
    return "i"


def epoch(iso):
    return datetime.fromisoformat(iso).timestamp() if iso else None


def percent(usage):
    if not usage:
        return None
    usage = json.loads(usage)
    return min(100, round(100 * usage["usedTokens"] / usage["maxTokens"]))


def threads(at=HERE):
    """Open threads. If there are too many, the busiest and newest are kept."""
    rows = at.query(THREADS)
    found = [{"pane": id_, "name": title, "root": root, "created": created, "updated": updated,
              "status": status(last, ended, visited, active, asking),
              "started": epoch(started) if active else None, "context": percent(usage)}
             for id_, title, created, updated, root, visited, last, ended, active, asking, started, usage in rows]
    return busiest(found)


def busiest(found):
    found = sorted(found, key=lambda t: t["updated"], reverse=True)
    found.sort(key=lambda t: "bwdi".index(t["status"]))
    kept = sorted(found[:MAX_THREADS], key=lambda t: t["created"])     # steady order while turning
    return [{k: v for k, v in t.items() if k not in ("created", "updated")} for t in kept]


def reply(thread, at=HERE):
    """The newest finished message from the agent."""
    rows = at.query("SELECT json_extract(payload_json, '$.text') FROM orchestration_v2_projection_messages"
                    " WHERE thread_id = ? AND role = 'assistant' AND streaming = 0"
                    " AND json_extract(payload_json, '$.text') <> '' ORDER BY created_at DESC LIMIT 1", (thread,))
    return rows[0][0] if rows else ""


def question(thread, at=HERE):
    """The one multiple-choice question a thread is waiting on, else None (approvals included)."""
    waiting = at.query("SELECT runtime_request_id, kind FROM orchestration_v2_projection_runtime_requests"
                       " WHERE thread_id = ? AND status = 'pending'", (thread,))
    if len(waiting) != 1 or waiting[0][1] != "user_input":
        return None
    items = at.query("SELECT payload_json FROM orchestration_v2_projection_turn_items WHERE thread_id = ?"
                     " AND type = 'user_input_request' AND json_extract(payload_json, '$.requestId') = ?"
                     " ORDER BY ordinal DESC LIMIT 1", (thread, waiting[0][0]))
    asked = json.loads(items[0][0]).get("questions", []) if items else []
    if len(asked) != 1 or asked[0].get("multiSelect"):
        return None
    options = [str(o["label"]) for o in asked[0].get("options", [])]
    if not 1 <= len(options) <= 7 or len(set(options)) != len(options):
        return None
    text = " ".join(asked[0]["question"].split())
    clipped = len(text) > MAX_TEXT
    return Question(text[:MAX_TEXT] + "..." if clipped else text,
                    tuple((str(i), o) for i, o in enumerate(options, 1)), clipped)


def command(args, text=None, timeout=30, flags=0):
    """Run `t3`, whichever way this machine installs it. Text travels on stdin, so the shell
    never sees it. On Windows the .cmd wrapper is bypassed: a batch file would act on % and &."""
    wrapper = HOME / "bin" / "t3.cmd"
    if wrapper.exists():          # Windows: the batch file only locates the real program
        found = re.search(r'^"([^"]+\.exe)" "([^"]+\.mjs)" %\*', wrapper.read_text("utf-8"), re.M)
        if found:
            exe, script = found.groups()
            env = {**os.environ, "ELECTRON_RUN_AS_NODE": "1", "T3CODE_HOME": str(HOME),
                   "T3CODE_CLI_PATH": str(HOME / "bin" / "t3.cmd"), "T3CODE_DESKTOP_CLI_LAUNCHER": "1"}
            return subprocess.run([exe, script, *args], input=(text or "").encode(), capture_output=True,
                                  timeout=timeout, creationflags=flags, env=env)
    exe = str(HOME / "bin" / "t3") if (HOME / "bin" / "t3").exists() else (shutil.which("t3") or "t3")
    return subprocess.run([exe, *args], input=(text or "").encode(), capture_output=True,
                          timeout=timeout, creationflags=flags, env={**os.environ, "T3CODE_HOME": str(HOME)})


def send(thread, text, flags=0, at=HERE):
    """Text travels on stdin. A thread waiting on a question takes it as the answer."""
    return at.command(["thread", "send", "--json", thread, "-"], text, flags=flags)


def was_answer(result):
    try:
        return result.returncode == 0 and json.loads(result.stdout).get("delivery") == "answered"
    except ValueError:
        return False


# -- plan limits
def limits():
    """[{name, percent, resets, checked}] that T3 Code last saw, for the services that report them."""
    out = []
    for cache in sorted((HOME / "caches").glob("*.json")):
        try:
            data = json.loads(cache.read_text("utf-8"))
            found = (data.get("usageLimits") or {}) if data.get("enabled") else {}
            for w in found.get("windows", []):
                name = {"session": "5-hour", "weekly": "Weekly"}.get(w.get("kind"), w["label"])
                out.append({"service": data["displayName"], "name": name, "percent": round(w["usedPercent"]),
                            "resets": epoch(w.get("resetsAt")), "checked": epoch(found["checkedAt"])})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue             # being written, or a new layout
    if len({w["service"] for w in out}) > 1:
        for w in out:
            w["name"] = f"{w['service']} {w['name']}"
    return out


# -- model and reasoning effort
def short(name):
    return name.removeprefix("Claude ")


def model(thread, at=HERE):
    """What a thread runs on and could run on, or None:
    {provider, slug, name, options, models: {slug: entry}, effort: (option id, chosen, [(id, label)]) or None}"""
    rows = at.query("SELECT json_extract(payload_json, '$.modelSelection')"
                    " FROM orchestration_v2_projection_threads WHERE thread_id = ?", (thread,))
    now = json.loads(rows[0][0]) if rows and rows[0][0] else {}
    provider = now.get("instanceId", "")
    cache = at.cache(provider) if re.fullmatch(r"[\w-]+", provider) else None
    if not cache:
        return None
    models = {m["slug"]: m for m in json.loads(cache)["models"]
              if not m.get("isLegacy") or m["slug"] == now["model"]}
    if now["model"] not in models:
        return None
    options = {o["id"]: o["value"] for o in now.get("options") or []}
    return {"provider": provider, "slug": now["model"], "name": short(models[now["model"]]["name"]), "options": options,
            "models": models, "effort": effort(models[now["model"]], options)}


def described(entry):
    return (entry.get("capabilities") or {}).get("optionDescriptors") or []


def effort(entry, options):
    for d in described(entry):
        if d["id"] in ("effort", "reasoningEffort") and d["type"] == "select":
            levels = [(o["id"], o["label"]) for o in d["options"] if o["id"] not in d.get("promptInjectedValues", ())]
            default = next((o["id"] for o in d["options"] if o.get("isDefault")), levels[0][0])
            return d["id"], options.get(d["id"], default), levels
    return None


def configure(thread, now, slug, level=None, flags=0, at=HERE):
    """Change the model or the effort, keeping every other option the model also has."""
    entry = now["models"][slug]
    allowed = {d["id"]: {o["id"] for o in d.get("options", ())} for d in described(entry)}
    options = {k: v for k, v in now["options"].items() if k in allowed and (not allowed[k] or v in allowed[k])}
    if level:
        options[effort(entry, {})[0]] = level
    args = ["thread", "configure", "--json", "--provider", now["provider"], "--model", slug]
    for k, v in options.items():
        args += ["--option", f"{k}={str(v).lower() if isinstance(v, bool) else v}"]
    return at.command([*args, thread], flags=flags)
