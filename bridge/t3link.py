"""T3 Code on any machine linked to the T3 Code on this computer, through its own interface for outside programs (MCP).

You approve it once in the browser (OAuth). Agent Dial uses that to read threads, send to them and settle them.
"""
import base64
import hashlib
import http.server as http_server
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

import t3code
from question import MAX_TEXT, Question

SCOPES = "orchestration:read orchestration:operate"
RUNNING = ("queued", "preparing", "starting", "running")


class SignInNeeded(Exception):
    pass


def origin():
    """This computer's own T3 Code. The sign-in is only ever sent there, never over a network."""
    port = json.loads((t3code.DATA / "server-runtime.json").read_text("utf-8"))["port"]
    return f"http://127.0.0.1:{int(port)}"


def http(url, body=None, headers=(), timeout=15):
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    kind = {} if data is None else {"Content-Type": "application/json"}
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        urllib.request.Request(url, data, kind | dict(headers)), timeout=timeout)


class Client:
    def __init__(self, vault, find=origin):
        self.vault, self.find = vault, find
        self.lock, self.session, self.count = threading.RLock(), None, 0
        self.kept = json.loads(vault.load("t3_code") or "null")          # {"token", "until"}

    @property
    def signed_in(self):
        return bool(self.kept)

    # -- signing in
    def sign_in(self, open_browser=webbrowser.open, wait=300):
        """Opens the approval page and waits for the answer. Raises RuntimeError with what went wrong."""
        base, got = self.find(), {}
        done = threading.Event()
        state, proof = secrets.token_urlsafe(24), secrets.token_urlsafe(48)

        class Answer(http_server.BaseHTTPRequestHandler):
            def do_GET(self):
                url = urllib.parse.urlsplit(self.path)
                q = dict(urllib.parse.parse_qsl(url.query))
                if url.path != "/callback" or not secrets.compare_digest(q.get("state", ""), state):
                    self.send_error(404)
                    return
                got.update(q)
                text = "Agent Dial is connected." if "code" in q else "Agent Dial was not connected."
                page = f"<!doctype html><title>Agent Dial</title><h2>{text}</h2><p>You can close this tab.".encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
                done.set()

            def log_message(self, *_):       # the address holds the code
                pass

        server = http_server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            back = f"http://127.0.0.1:{server.server_port}/callback"
            client = json.load(http(base + "/oauth/mcp/register", {
                "client_name": "Agent Dial", "redirect_uris": [back], "token_endpoint_auth_method": "none"}))["client_id"]
            challenge = base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).decode().rstrip("=")
            open_browser(base + "/oauth/mcp/authorize?" + urllib.parse.urlencode({
                "response_type": "code", "client_id": client, "redirect_uri": back, "state": state, "scope": SCOPES,
                "code_challenge": challenge, "code_challenge_method": "S256", "resource": base + "/mcp"}))
            if not done.wait(wait):
                raise RuntimeError("The request wasn't approved in the browser. Try again.")
            if "code" not in got:
                raise RuntimeError("T3 Code rejected the request: " + got.get("error_description", got.get("error", "declined"))[:150])
            form = urllib.parse.urlencode({
                "grant_type": "authorization_code", "code": got["code"], "redirect_uri": back, "client_id": client,
                "code_verifier": proof, "resource": base + "/mcp"}).encode()
            token = json.load(http(base + "/oauth/mcp/token", form, {"Content-Type": "application/x-www-form-urlencoded"}))
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"T3 Code rejected the sign-in ({e.code}).") from None
        except (OSError, KeyError, ValueError) as e:
            raise RuntimeError(f"Can't reach T3 Code. Check that it's running. ({type(e).__name__})") from None
        finally:
            server.shutdown()
            server.server_close()
        with self.lock:
            self.kept = {"token": token["access_token"], "until": time.time() + token.get("expires_in", 0)}
            self.session = None
            self.vault.save("t3_code", json.dumps(self.kept))

    def sign_out(self):
        with self.lock:
            self.kept = self.session = None
            self.vault.forget("t3_code")

    # -- calls
    def post(self, method, params, notify=False):
        if not self.kept:
            raise SignInNeeded
        self.count += 1
        body = {"jsonrpc": "2.0", "method": method, "params": params} | ({} if notify else {"id": self.count})
        headers = {"Authorization": "Bearer " + self.kept["token"], "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": "2025-06-18"} | ({"Mcp-Session-Id": self.session} if self.session else {})
        try:
            with http(self.find() + "/mcp", body, headers) as r:
                session, kind, data = r.headers.get("Mcp-Session-Id"), r.headers.get("Content-Type", ""), r.read()
        except urllib.error.HTTPError as e:
            if e.code == 401:                # ended, or revoked in T3 Code
                self.sign_out()
                raise SignInNeeded from None
            if e.code == 404:
                self.session = None          # T3 Code restarted
            raise
        if session:
            self.session = session
        if notify:
            return None
        replies = [l[5:] for l in data.decode("utf-8").splitlines() if l.startswith("data:")] \
            if "event-stream" in kind else [data]
        for reply in map(json.loads, filter(None, replies)):
            if reply.get("id") == self.count:
                if "error" in reply:
                    raise RuntimeError(str(reply["error"].get("message"))[:200])
                return reply["result"]
        raise RuntimeError("T3 Code didn't respond")

    def call(self, tool, **args):
        with self.lock:
            if not self.session:
                self.post("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                         "clientInfo": {"name": "Agent Dial", "version": "1"}})
                self.session = self.session or "none"
                self.post("notifications/initialized", {}, notify=True)
            out = self.post("tools/call", {"name": tool, "arguments": args})
        text = "".join(c.get("text", "") for c in out.get("content", []))
        if out.get("isError"):
            raise RuntimeError(text[:200] or "refused")
        found = out["structuredContent"] if "structuredContent" in out else json.loads(text)
        if isinstance(found, dict) and found.get("_tag", "").endswith("Error"):
            raise RuntimeError(str(found.get("message", "refused"))[:200])
        return found

    def environments(self):
        """[{environmentId, label, status}] linked to this computer's T3 Code."""
        return self.call("t3_environment_links")["links"]

    def threads(self, env):
        """Open threads there. `state` is w, b, or how the last run ended."""
        out = []
        for t in self.call("t3_thread_list", environmentId=env, allProjects=True, settled=False, snoozed=False,
                           limit=20)["threads"]:
            if t.get("relationshipToParent") == "subagent":
                continue
            asks = t.get("waitingForInput") or t["status"] == "waiting" and not t.get("blockedOnThreadWait")
            out.append({"id": t["threadId"], "name": t["title"], "created": t["createdAt"], "updated": t["updatedAt"],
                        "state": "b" if asks else "w" if t["status"] in (*RUNNING, "waiting") else t["status"]})
        return out

    def reply(self, env, thread):
        items = self.call("t3_thread_read", environmentId=env, threadId=thread, limit=10, maxCharsPerItem=5000)["items"]
        return next((i["text"] for i in sorted(items, key=lambda i: -i["position"])
                     if i["type"] == "assistant_message" and i.get("text")), "")

    def asked(self, env, thread):
        """(request id, question id, Question) for a single multiple-choice question, else None."""
        ids = self.call("t3_pending_request", action="list", environmentId=env, threadId=thread)["requestIds"]
        if len(ids) != 1:
            return None
        q = self.call("t3_pending_request", action="read", environmentId=env, threadId=thread, requestId=ids[0])["questions"]
        if len(q) != 1 or q[0].get("multiSelect"):
            return None
        options = [str(o["label"]) for o in q[0].get("options", [])]
        if not 1 <= len(options) <= 7 or len(set(options)) != len(options):
            return None
        text = " ".join(q[0]["question"].split())
        long = len(text) > MAX_TEXT
        return ids[0], q[0]["id"], Question(text[:MAX_TEXT] + "..." if long else text,
                                            tuple((str(i), o) for i, o in enumerate(options, 1)), long)

    def answer(self, env, thread, label):
        now = self.asked(env, thread)
        if not now or label not in [o for _, o in now[2].options]:
            return False                     # it has changed meanwhile
        self.call("t3_pending_request", action="respond", environmentId=env, threadId=thread, requestId=now[0],
                  answers={now[1]: label})
        return True

    def settle(self, env, thread):
        """`env` is None for this computer's own threads."""
        self.call("t3_thread_organize", action="settle", threadId=thread, **({"environmentId": env} if env else {}))

    def send(self, env, thread, text):
        self.call("t3_thread_send", environmentId=env, threadId=thread, message=text, mode="queue")
