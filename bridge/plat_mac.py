"""macOS stand-ins for the Windows-only parts of the bridge: process flags, typing into the
focused window, bringing a window forward, secrets, notifications, dialogs and one-copy control.

Only imported on macOS; the Windows path never sees this file."""
import fcntl
import json
import os
import subprocess
import time
from pathlib import Path

SERVICE = "com.forgotabtdre.agent-dial"


# ---------------------------------------------------------------- subprocess

def no_flags():
    """`creationflags` for subprocess.run: nothing special on macOS."""
    return 0


def spawn(args, **kw):
    """Start a program detached, without a terminal window."""
    kw.setdefault("stdout", subprocess.DEVNULL)
    kw.setdefault("stderr", subprocess.DEVNULL)
    return subprocess.Popen(args, start_new_session=True, **kw)


# ---------------------------------------------------------------- typing

def type_text(text):
    """Type into the focused window with CGEvents, one character at a time. Never presses Enter.

    Each event is kept until the end: pyobjc may otherwise release it twice once the autorelease
    pool drains, which crashes the process."""
    from Quartz import (CGEventCreateKeyboardEvent, CGEventKeyboardSetUnicodeString, CGEventPost,
                        CGPreflightPostEventAccess, CGRequestPostEventAccess, kCGHIDEventTap)
    text = " ".join(text.split())
    if not CGPreflightPostEventAccess():
        CGRequestPostEventAccess()          # ask for Accessibility, then let the caller say no
        return False
    keep = []
    try:
        for ch in text:
            length = len(ch.encode("utf-16-le")) // 2      # UTF-16 code units, as the event wants
            for down in (True, False):
                event = CGEventCreateKeyboardEvent(None, 0, down)
                if not event:
                    return False
                CGEventKeyboardSetUnicodeString(event, length, ch)
                CGEventPost(kCGHIDEventTap, event)
                keep.append(event)
    finally:
        keep.clear()
    return True


def bring_forward(pid):
    """Show the window a session runs in, using accessibility. False without permission or when there is no window."""
    from ApplicationServices import (AXUIElementCreateApplication, AXUIElementCopyAttributeValue,
                                     AXUIElementSetAttributeValue, kAXWindowsAttribute, kAXMainAttribute,
                                     kAXMinimizedAttribute)
    from AppKit import NSRunningApplication
    import direct
    # The pid is a command line process, which is no app: AppKit knows only the app it runs in.
    pid = next((p.pid for p in direct.ancestors(pid)
                if NSRunningApplication.runningApplicationWithProcessIdentifier_(p.pid)), None)
    if pid is None:
        return False
    from AppKit import NSApplicationActivateAllWindows, NSApplicationActivateIgnoringOtherApps
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is None:
        return False
    app.activateWithOptions_(int(NSApplicationActivateAllWindows) | int(NSApplicationActivateIgnoringOtherApps))
    element = AXUIElementCreateApplication(pid)
    err, windows = AXUIElementCopyAttributeValue(element, kAXWindowsAttribute, None)
    if err or not windows:
        time.sleep(0.3)
        return bool(app.isActive())
    window = windows[0]
    _, minimized = AXUIElementCopyAttributeValue(window, kAXMinimizedAttribute, None)
    if minimized is not None and bool(minimized):
        AXUIElementSetAttributeValue(window, kAXMinimizedAttribute, False)
    AXUIElementSetAttributeValue(element, kAXMainAttribute, True)
    time.sleep(0.3)
    return bool(app.isActive())


# ---------------------------------------------------------------- secrets

class _Security:
    """The login keychain through Security.framework: add, find and delete one generic password.

    The `security` command line mangles non-ASCII secrets, so the framework is used directly."""

    UTF8 = 0x08000100

    def __init__(self):
        import ctypes
        self.ct = ctypes
        self.sec = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
        self.core = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        core = self.core
        core.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        core.CFStringCreateWithCString.restype = ctypes.c_void_p
        core.CFDictionaryCreate.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                            ctypes.POINTER(ctypes.c_void_p), ctypes.c_long,
                                            ctypes.c_void_p, ctypes.c_void_p]
        core.CFDictionaryCreate.restype = ctypes.c_void_p
        core.CFDataCreate.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long]
        core.CFDataCreate.restype = ctypes.c_void_p
        core.CFDataGetBytePtr.argtypes = [ctypes.c_void_p]
        core.CFDataGetBytePtr.restype = ctypes.c_char_p
        core.CFDataGetLength.argtypes = [ctypes.c_void_p]
        core.CFDataGetLength.restype = ctypes.c_long
        core.CFRelease.argtypes = [ctypes.c_void_p]
        self.sec.SecItemAdd.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        self.sec.SecItemAdd.restype = ctypes.c_int
        self.sec.SecItemCopyMatching.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        self.sec.SecItemCopyMatching.restype = ctypes.c_int
        self.sec.SecItemDelete.argtypes = [ctypes.c_void_p]
        self.sec.SecItemDelete.restype = ctypes.c_int
        self.K = {name: ctypes.c_void_p.in_dll(self.sec, name) for name in
                  ("kSecClass", "kSecClassGenericPassword", "kSecAttrService", "kSecAttrAccount",
                   "kSecValueData", "kSecReturnData")}
        self.TRUE = ctypes.c_void_p.in_dll(core, "kCFBooleanTrue")

    def _query(self, service, account, with_data=False, secret=None):
        ct = self.ct
        pairs = [(self.K["kSecClass"], self.K["kSecClassGenericPassword"]),
                 (self.K["kSecAttrService"], self._string(service)),
                 (self.K["kSecAttrAccount"], self._string(account))]
        if with_data:
            pairs.append((self.K["kSecReturnData"], self.TRUE))
        if secret is not None:
            pairs.append((self.K["kSecValueData"], secret))
        keys = (ct.c_void_p * len(pairs))(*[k for k, _ in pairs])
        vals = (ct.c_void_p * len(pairs))(*[v for _, v in pairs])
        return self.core.CFDictionaryCreate(None, keys, vals, len(pairs), None, None)

    def _string(self, text):
        return self.core.CFStringCreateWithCString(None, text.encode("utf-8"), self.UTF8)

    def get(self, service, account):
        """The secret's bytes, or None when there is none."""
        query = self._query(service, account, with_data=True)
        result = self.ct.c_void_p()
        try:
            err = self.sec.SecItemCopyMatching(query, self.ct.byref(result))
            if err or not result.value:
                return None
            length = self.core.CFDataGetLength(result)
            data = self.core.CFDataGetBytePtr(result)
            return data[:length] if data else b""
        finally:
            if result.value:
                self.core.CFRelease(result)
            self.core.CFRelease(query)

    def put(self, service, account, secret):
        """Store the secret's bytes, replacing anything already there. Raises OSError on refusal."""
        data = self.core.CFDataCreate(None, secret, len(secret))
        query = self._query(service, account, secret=data)
        try:
            self.sec.SecItemDelete(self._query(service, account))   # may be "not found"; that is fine
            err = self.sec.SecItemAdd(query, None)
            if err:
                raise OSError(err, f"the keychain refused it ({err})")
        finally:
            self.core.CFRelease(data)
            self.core.CFRelease(query)

    def drop(self, service, account):
        query = self._query(service, account)
        try:
            self.sec.SecItemDelete(query)
        finally:
            self.core.CFRelease(query)


class Vault:
    """Secrets in the login keychain, one generic password per name."""

    def __init__(self, file):
        self.file = file        # same constructor as the Windows vault; the file is unused
        self._security = None

    @property
    def security(self):
        if self._security is None:
            self._security = _Security()
        return self._security

    def load(self, name):
        data = self.security.get(SERVICE, name)
        return data.decode("utf-8") if data is not None else None

    def save(self, name, secret):
        self.security.put(SERVICE, name, secret.encode("utf-8"))

    def forget(self, name):
        self.security.drop(SERVICE, name)


# ---------------------------------------------------------------- notifications and dialogs

def notify(title, text=""):
    """A notification through the script engine; nothing happens if it is not allowed."""
    script = f'display notification {json.dumps(text)} with title {json.dumps(title)}'
    subprocess.run(["osascript", "-e", script], capture_output=True, timeout=10, check=False)


def ask_yes_no(title, text):
    """Yes or no, no the default. Used before an agent may act unasked."""
    script = (f'display dialog {json.dumps(text)} with title {json.dumps(title)} '
              'buttons {"No", "Yes"} default button "No" with icon caution')
    r = subprocess.run(["osascript", "-e", script], capture_output=True, timeout=300)
    return "Yes" in r.stdout.decode()


# ---------------------------------------------------------------- one copy

LOCK = Path("/tmp/agent-dial.lock")
_locked = None        # kept open for as long as this copy holds the lock


def lock_free():
    """Whether no copy holds the lock. Tries it and lets go at once, so nothing is kept.

    Opened without truncating, so it cannot empty the file the running copy wrote its pid to."""
    try:
        handle = open(LOCK, "a")
    except OSError:
        return False
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False
    finally:
        handle.close()


def only_copy(wait=0):
    """Hold a lock file; two copies would fight over the dial.

    The handle is kept in a module global: once it is collected the lock goes with it, and a
    second copy would start even while this one runs."""
    global _locked
    deadline = time.time() + wait
    while True:
        try:
            handle = open(LOCK, "w")
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            handle.write(str(os.getpid()))
            handle.flush()
            _locked = handle
            return True
        except OSError:
            handle.close()
            if time.time() >= deadline:
                return False
            time.sleep(0.2)


def release():
    """Let go of the lock, so another copy may take it. Used before a restart."""
    global _locked
    if _locked is not None:
        try:
            _locked.close()
        except OSError:
            pass
        _locked = None


def message_box(text, title="Agent Dial"):
    """A dialog for when there is no terminal to print to."""
    script = (f'display dialog {json.dumps(text)} with title {json.dumps(title)} '
              'buttons {"OK"} default button "OK" with icon stop')
    subprocess.run(["osascript", "-e", script], capture_output=True, timeout=120, check=False)


def open_path(path):
    subprocess.Popen(["open", str(path)], start_new_session=True)