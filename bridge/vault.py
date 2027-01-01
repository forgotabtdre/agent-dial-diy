"""Secrets kept on this computer, encrypted by Windows so that only this Windows account can read them."""
import base64
import ctypes
import json
from ctypes import wintypes


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _crypt(name, data):
    dll, free = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32").LocalFree
    free.argtypes = [ctypes.c_void_p]
    buffer = ctypes.create_string_buffer(data, len(data))
    given, out = _Blob(len(data), buffer), _Blob()
    if not getattr(dll, name)(ctypes.byref(given), None, None, None, None, 1, ctypes.byref(out)):     # 1: never ask
        raise OSError(ctypes.get_last_error(), "Windows could not encrypt or decrypt a secret")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        free(out.data)


class Vault:
    def __init__(self, file):
        self.file = file

    def _all(self):
        try:
            return json.loads(self.file.read_text("utf-8"))
        except (OSError, ValueError):
            return {}

    def _write(self, all_):
        fresh = self.file.with_suffix(".new")
        fresh.write_text(json.dumps(all_, indent=2), "utf-8")
        fresh.replace(self.file)

    def load(self, name):
        """The secret, or None if there is none that this account can read."""
        kept = self._all().get(name)
        try:
            return _crypt("CryptUnprotectData", base64.b64decode(kept)).decode() if kept else None
        except (OSError, ValueError):
            return None

    def save(self, name, secret):
        self._write(self._all() | {name: base64.b64encode(_crypt("CryptProtectData", secret.encode())).decode()})

    def forget(self, name):
        self._write({k: v for k, v in self._all().items() if k != name})
