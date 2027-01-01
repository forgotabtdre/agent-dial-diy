"""Claude Code and Codex sessions on this computer that run in their own app or a plain terminal.

Claude Code lists its sessions itself (`claude agents --json`). Codex has no such list, so hooks in its config.toml
leave a small file for each event."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import psutil

IS_MAC = sys.platform == "darwin"

HOME = Path.home()
CLAUDE = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
CODEX = Path(os.environ.get("CODEX_HOME") or HOME / ".codex")
ID = re.compile(r"[A-Za-z0-9-]{8,64}")
RECENT_S = 12 * 3600          # idle sessions untouched for longer are left out


# ---------------------------------------------------------------- which program a session runs in

def ancestors(pid):
    if not pid:
        return []
    try:
        return [psutil.Process(pid), *psutil.Process(pid).parents()]
    except psutil.Error:
        return []


def place(pid):
    """"" inside Herdr or T3 Code, which show their own agents; else where to find it."""
    names = [p.name().lower() for p in ancestors(pid)]
    if any(n.startswith(("herdr", "t3")) for n in names):
        return ""
    if IS_MAC:
        # On macOS the parent of a session is usually the terminal or the app itself.
        parent = names[1] if len(names) > 1 else ""
        return "" if parent.startswith(("herdr", "t3")) else ("app" if parent in (
            "code", "cursor", "iterm2", "terminal", "warp", "hyper", "alacritty", "kitty", "wezfurlong",
            "tmux", "sshd", "launchd") else "terminal")
    return "app" if names[1:2] == [names[0]] or any(n.startswith("chatgpt") for n in names) else "terminal"


def bring_forward(pid):
    """Show the window a session runs in. False if there is none, or the system keeps another in front."""
    if IS_MAC:
        import plat_mac
        return plat_mac.bring_forward(pid)
    import ctypes
    from ctypes import wintypes
    user, found = ctypes.windll.user32, []
    pids = [p.pid for p in ancestors(pid) if p.name().lower() != "explorer.exe"]
    user.GetForegroundWindow.restype = wintypes.HWND

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(hwnd, _):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        if owner.value in pids and user.IsWindowVisible(wintypes.HWND(hwnd)) and user.GetWindowTextLengthW(wintypes.HWND(hwnd)):
            found.append((pids.index(owner.value), hwnd))
        return True
    user.EnumWindows(look, 0)
    if not found:
        return False
    hwnd = wintypes.HWND(min(found, key=lambda f: f[0])[1])
    if user.IsIconic(hwnd):
        user.ShowWindow(hwnd, 9)             # SW_RESTORE
    if user.GetForegroundWindow() != hwnd.value and not user.SetForegroundWindow(hwnd):
        # Windows lets only the program in front hand over; borrow its place.
        front = user.GetWindowThreadProcessId(wintypes.HWND(user.GetForegroundWindow()), None)
        me = ctypes.windll.kernel32.GetCurrentThreadId()
        user.AttachThreadInput(me, front, True)
        user.BringWindowToTop(hwnd)
        user.SetForegroundWindow(hwnd)
        user.AttachThreadInput(me, front, False)
    time.sleep(0.3)
    return user.GetForegroundWindow() == hwnd.value


# ---------------------------------------------------------------- Claude Code

def claude_program():
    own = shutil.which("claude")
    if own:
        return own
    if IS_MAC:
        apps = Path("/Applications/Claude Code.app/Contents/MacOS")
        found = next(apps.glob("*"), None)
        return str(found) if found else None
    own = HOME / ".local/bin/claude.exe"
    if Path(own).exists():
        return str(own)
    apps = Path(os.environ.get("APPDATA", "")) / "Claude/claude-code"      # the desktop app's own copy
    return max(map(str, apps.glob("*/claude.exe")), key=os.path.getmtime, default=None)


def claude_touched():
    """Changes when a session does. Only a hint of when to ask again."""
    try:
        return max((f.stat().st_mtime for f in (CLAUDE / "sessions").iterdir()), default=0)
    except OSError:
        return 0


def claude_sessions(flags=0):
    """[{id, name, state: w/b/i, pid, where}] outside Herdr and T3 Code, or None if Claude Code can't say."""
    r = subprocess.run([claude_program(), "agents", "--json"], capture_output=True, stdin=subprocess.DEVNULL,
                       timeout=20, creationflags=flags)
    try:
        return pick_claude(json.loads(r.stdout), place, claude_used)
    except (ValueError, TypeError, AttributeError):
        return None


def claude_used(pid):
    try:
        return (CLAUDE / f"sessions/{pid}.json").stat().st_mtime
    except OSError:
        return time.time()


def pick_claude(listed, place, used):
    states = {"busy": "w", "waiting": "b", "working": "w", "blocked": "b", "failed": "b"}
    out, elsewhere = {}, set()
    for s in listed:
        sid, pid = s.get("sessionId") or "", s.get("pid")
        if not ID.fullmatch(sid):
            continue
        where = "in background" if s.get("kind") == "background" else place(pid)
        if not where:                        # moved into T3 Code: its old window may still be open
            elsewhere.add(sid)
            continue
        state = states.get(s.get("status") or s.get("state"), "i")
        if state == "i" and (not pid or time.time() - used(pid) > RECENT_S):
            continue
        if sid not in out or "bwi".index(state) < "bwi".index(out[sid]["state"]):
            out[sid] = {"id": sid, "name": s.get("name") or Path(s.get("cwd") or "").name or "Claude", "state": state,
                        "pid": pid, "where": where, "started": (s.get("startedAt") or 0) / 1000}
    return sorted((s for sid, s in out.items() if sid not in elsewhere), key=lambda s: s["started"])


def claude_reply(sid):
    """The last thing Claude said, from the session's transcript."""
    file = next(iter((CLAUDE / "projects").glob(f"*/{sid}.jsonl")), None) if ID.fullmatch(sid) else None
    if not file:
        return ""
    with file.open("rb") as f:
        f.seek(max(0, file.stat().st_size - 4_000_000))
        lines = f.read().splitlines()
    for line in reversed(lines):
        if b'"assistant"' not in line:
            continue
        try:
            entry = json.loads(line)
            if entry.get("type") == "assistant" and not entry.get("isSidechain"):
                text = "\n".join(c["text"] for c in entry["message"]["content"] if c.get("type") == "text").strip()
                if text:
                    return text
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return ""


# ---------------------------------------------------------------- Codex

BEGIN, END = "# >>> Agent Dial: tells the dial what Codex is doing", "# <<< Agent Dial"
EVENTS = ("SessionStart", "UserPromptSubmit", "PermissionRequest", "PostToolUse", "Stop", "Interrupt", "SessionEnd")
SCRIPT = r"""# Written by Agent Dial. Leaves one small file per Codex event for it to read.
$ErrorActionPreference = 'SilentlyContinue'
$at = [DateTime]::UtcNow.Ticks
$folder = Join-Path $PSScriptRoot 'codex'
if (@(Get-ChildItem $folder -Filter *.json).Count -gt 500) { exit 0 }     # Agent Dial isn't reading them
$text = (New-Object IO.StreamReader([Console]::OpenStandardInput(), [Text.Encoding]::UTF8)).ReadToEnd()
$e = $null
try { $e = $text | ConvertFrom-Json } catch {}
if (-not $e) {                                                            # too long for this PowerShell
    $e = @{}
    foreach ($k in 'session_id', 'hook_event_name', 'turn_id') { if ($text -match "`"$k`"\s*:\s*`"([^`"]+)`"") { $e[$k] = $Matches[1] } }
}
function Cut($s, $n) { $s = [string]$s; if ($s.Length -gt $n) { $s.Substring(0, $n) } else { $s } }
$out = @{ session = $e.session_id; event = $e.hook_event_name; turn = $e.turn_id; cwd = $e.cwd
          prompt = (Cut $e.prompt 200); reply = (Cut $e.last_assistant_message 6000) }
if ($e.hook_event_name -in 'SessionStart', 'UserPromptSubmit') {
    $id = $PID
    for ($i = 0; $i -lt 8 -and $id; $i++) {
        $p = Get-CimInstance Win32_Process -Filter "ProcessId=$id" -Property ProcessId, ParentProcessId, Name
        if ($p.Name -like 'codex*') { $out.pid = $p.ProcessId; break }
        $id = $p.ParentProcessId
    }
}
$file = Join-Path $folder ('{0:D20}-{1}' -f $at, $PID)
[IO.File]::WriteAllText("$file.tmp", ($out | ConvertTo-Json -Compress))
[IO.File]::Move("$file.tmp", "$file.json")
exit 0
"""


def codex_block(script):
    command = f'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{script}"'
    parts = [BEGIN]
    for event in EVENTS:
        end = event == "SessionEnd"          # always waited for, up to 3 seconds
        parts += [f"[[hooks.{event}]]", f"[[hooks.{event}.hooks]]", 'type = "command"', f"command = {json.dumps(command)}",
                  "timeout = 3" if end else "timeout = 10", *([] if end else ["async = true"])]
    return "\n".join([*parts, END]) + "\n"


def without_block(text):
    return re.sub(rf"\n?{re.escape(BEGIN)}.*?{re.escape(END)}\n?", "", text, flags=re.S)


def codex_connected():
    try:
        return BEGIN in (CODEX / "config.toml").read_text("utf-8")
    except (OSError, ValueError):
        return False


def write_codex(change):
    """Rewrite config.toml with change(text), leaving everything else in it as it was."""
    file = CODEX / "config.toml"
    raw = file.read_bytes().decode("utf-8") if file.exists() else ""
    old = raw.replace("\r\n", "\n")
    try:
        before, new = tomllib.loads(without_block(old)), change(without_block(old))
        after = tomllib.loads(without_block(new))
        tomllib.loads(new)
    except tomllib.TOMLDecodeError:
        raise ValueError("Can't safely edit Codex's config.toml. The file wasn't changed.") from None
    if before != after:
        raise ValueError("Can't edit Codex's config.toml without affecting other settings. The file wasn't changed.")
    if raw:
        shutil.copy(file, file.with_name("config.toml.before-agent-dial"))
    fresh = file.with_name("config.toml.new")
    fresh.write_bytes((new.replace("\n", "\r\n") if "\r\n" in raw else new).encode())
    fresh.replace(file)
    return before


def codex_connect(data):
    if IS_MAC:
        raise ValueError("Connecting Codex isn't available on macOS yet.")
    if not CODEX.is_dir():
        raise ValueError("Codex isn't set up on this computer. Install it and open it once, then try again.")
    script = data / "codex-hook.ps1"
    (data / "codex").mkdir(parents=True, exist_ok=True)
    script.write_text(SCRIPT, "utf-8-sig")
    now = write_codex(lambda text: (text.rstrip("\n") + "\n\n" if text.strip() else "") + codex_block(script))
    if now.get("features", {}).get("hooks") is False:
        return "Hooks added, but hooks are disabled in Codex's config.toml ([features] hooks = false)."
    return "Hooks added. Trust them in Codex to finish connecting."


def codex_disconnect():
    write_codex(lambda text: text)


class CodexSessions:
    """What the hooks have said so far, by session."""

    def __init__(self, folder):
        self.folder, self.all = folder, {}

    def read(self):
        for f in sorted(self.folder.glob("*.json")):
            try:
                self.take(json.loads(f.read_text("utf-8-sig")), int(f.name[:20]) / 1e7 - 62135596800)
            except (OSError, ValueError, TypeError, AttributeError):
                pass
            f.unlink(missing_ok=True)

    def take(self, e, at):
        sid, event, turn = e.get("session") or "", e.get("event"), e.get("turn")
        if not ID.fullmatch(sid) or event not in EVENTS:
            return
        if event == "SessionEnd":
            self.all.pop(sid, None)
            return
        s = self.all.setdefault(sid, {"id": sid, "name": Path(e.get("cwd") or "").name or "Codex", "state": "i", "pid": None,
                                      "reply": "", "over": None, "titled": False, "started": at})
        s["at"], s["pid"] = at, e.get("pid") or s["pid"]
        if event == "UserPromptSubmit":
            if not turn or s["over"] != turn:        # else it came later than its own turn's end
                s["state"], s["over"] = "w", None
            if e.get("prompt") and not s["titled"]:
                s["name"], s["titled"] = " ".join(e["prompt"].split())[:60], True
        elif event in ("Stop", "Interrupt"):
            s["state"], s["over"], s["reply"] = "i", turn or True, e.get("reply") or s["reply"]
        elif event in ("PermissionRequest", "PostToolUse") and not (s["over"] and s["over"] in (turn, True)):
            s["state"] = "b" if event == "PermissionRequest" else "w"      # hooks run side by side: one may come late

    def sessions(self, place=place, alive=psutil.pid_exists):
        out, now = [], time.time()
        for sid, s in list(self.all.items()):
            # Without its process to go by, silence for an hour means it is gone.
            if (s["pid"] and not alive(s["pid"])) or now - s["at"] > (RECENT_S if s["pid"] or s["state"] == "i" else 3600):
                del self.all[sid]
                continue
            where = place(s["pid"]) if s["pid"] else "session"
            if where:
                out.append({**s, "where": where})
        return sorted(out, key=lambda s: s["started"])
