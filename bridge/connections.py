"""The app's window: a page served to this computer only, shown in a browser app window.

On Windows it is Edge in app mode; on macOS, a window of its own (window_mac.py)."""
import ctypes
import hmac
import json
import logging
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

IS_MAC = sys.platform == "darwin"

log = logging.getLogger("agent-dial")
HOST = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*")
OP = ("token_host", "token_vault", "token_item")
PAGE = Path(__file__).with_name("window.html")
TITLE = "Agent Dial"
ACTIONS = {"state", "change", "show", "brightness", "prompts", "add_machine", "remove_machine", "t3_connect", "t3_disconnect", "codex_connect", "codex_disconnect",
           "t3_add", "test_home", "save_home", "remove_home", "wifi", "setup", "lesson", "lights", "open_guide", "flash", "load_voice", "try_voice", "stop_voice", "reset_dial", "restart", "report", "open_report", "new_issue", "open_log", "open_folder"}


def lines(text):
    found = [" ".join(l.split()) for l in text.splitlines() if l.strip()]
    if len(found) > 12 or any(len(l) > 300 for l in found):
        raise ValueError("You can save up to 12 quick prompts of up to 300 characters each.")
    return found


def check(hosts, ha):
    """(remotes, home_assistant) from the typed text. Raises ValueError with what to fix."""
    remotes = [h for h in re.split(r"[\s,]+", hosts) if h]
    for h in remotes:
        if not HOST.fullmatch(h):
            raise ValueError(f"{h!r} is not a valid SSH host name.")
    ha = {k: v.strip() for k, v in ha.items()}
    if not ha["url"]:
        return remotes, None
    if not re.fullmatch(r"https?://[^/\s]+/?", ha["url"]):
        raise ValueError("Enter the Home Assistant address in the form http://192.168.1.5:8123")
    if not any(ha.get(k) for k in OP):        # the token is in this computer's own store
        ha = {k: v for k, v in ha.items() if k not in OP}
    elif not ha["token_vault"] or not ha["token_item"]:
        raise ValueError("Enter the 1Password vault and item.")
    elif ha["token_host"] and not HOST.fullmatch(ha["token_host"]):
        raise ValueError("The SSH computer name isn't valid. Leave it blank to use 1Password on this computer.")
    if not re.fullmatch(r"(light\.\w+)?", ha["light"]) or not re.fullmatch(r"\w*", ha["printer"]):
        raise ValueError("The light or printer name isn't valid.")
    return remotes, ha


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False          # on Windows, reuse would let another program share the port


class Window:
    """`hooks` has a method for each of ACTIONS. Each request must carry the key, which only the window is given."""

    def __init__(self, hooks, profile, again=""):
        port, _, key = again.partition(" ")
        self.hooks, self.profile, self.key = hooks, profile, key or secrets.token_urlsafe(32)
        for _ in range(8):               # the copy before may still be letting go of the port
            try:
                self.server = Server(("127.0.0.1", int(port or 0)), self.handler())
                break
            except OSError:
                time.sleep(0.25)
        else:
            self.server = Server(("127.0.0.1", 0), self.handler())
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True, name="window").start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def address(self):
        """Kept for the next run, so a window left open carries on with it."""
        return f"{self.port} {self.key}"

    def url(self):
        return f"http://127.0.0.1:{self.port}/#{self.key}"        # what follows # is never sent or logged

    def open(self):
        if IS_MAC:
            import window_mac
            window_mac.show()
            return
        url = self.url()
        import ctypes
        user = ctypes.windll.user32
        user.FindWindowW.restype = ctypes.c_void_p
        found = user.FindWindowW("Chrome_WidgetWin_1", TITLE)
        if found:
            found = ctypes.c_void_p(found)
            if user.IsIconic(found):
                user.ShowWindow(found, 9)          # SW_RESTORE
            user.SetForegroundWindow(found)
            return
        edge = next((p for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")
                     if (p := Path(os.environ.get(v, "")) / "Microsoft/Edge/Application/msedge.exe").exists()), None)
        if not edge:
            webbrowser.open(url)
            return
        subprocess.Popen([str(edge), f"--app={url}", f"--user-data-dir={self.profile}", "--window-size=960,760",
                          "--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-extensions"])

    def handler(window):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def say(self, code, body, kind="application/json"):
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                for name, value in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                                    ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                                    ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src "
                                     "'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; form-action 'none'")):
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def ours(self):              # not another site's name pointed at this computer
                return self.headers.get("Host") == f"127.0.0.1:{window.port}"

            def do_GET(self):
                if self.ours() and self.path == "/":
                    self.say(200, PAGE.read_bytes(), "text/html; charset=utf-8")
                else:
                    self.say(404, {})

            def do_POST(self):
                size, action = int(self.headers.get("Content-Length") or 0), self.path.removeprefix("/api/")
                if not self.ours() or not hmac.compare_digest(self.headers.get("X-Key", "").encode(), window.key.encode()):
                    return self.say(403, {"error": "This window is out of date. Close it and open Agent Dial again."})
                if action not in ACTIONS or not 0 <= size < 100_000:
                    return self.say(404, {"error": "Unknown request."})
                try:
                    out = getattr(window.hooks, action)(**json.loads(self.rfile.read(size) or b"{}"))
                    self.say(200, {"out": out, "state": None if out == "restarting" else window.hooks.state()})
                except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as e:
                    self.say(400, {"error": "The request timed out. Try again." if isinstance(e, subprocess.TimeoutExpired) else
                                   str(e) or type(e).__name__})
                except Exception as e:
                    log.exception("window: %s", action)
                    self.say(500, {"error": f"Unexpected error ({type(e).__name__}). See the log on the General page."})
        return Handler
