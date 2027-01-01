"""Microphone and speaker control on macOS: which input is the default, whether it is muted,
opening a muted one for push to talk, and the system volume — the jobs pcaudio.py needs on Windows.

Everything goes through Core Audio's property API (read with pyobjc, CFStrings decoded with ctypes);
osascript is only the fallback for the output volume, which has no scripting-free equivalent here."""
import ctypes
import logging
import re
import struct
import subprocess
import threading
import time

import CoreAudio as ca
import objc

log = logging.getLogger("agent-dial")

GLOBAL = ca.kAudioObjectPropertyScopeGlobal
INPUT = ca._fourcc("inpt") if hasattr(ca, "_fourcc") else 0x696E7074
OUTPUT = ca._fourcc("outp") if hasattr(ca, "_fourcc") else 0x6F757470
MAIN = ca.kAudioObjectPropertyElementMain
MUTE = 0x6D757465                      # kAudioDevicePropertyMute
MAST_VOLUME = 0x766D7663               # kAudioDevicePropertyVolumeScalar output scope
UTF8 = 0x08000100                      # kCFStringEncodingUTF8

_cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
_cf.CFStringGetCStringPtr.restype = ctypes.c_char_p
_cf.CFStringGetCStringPtr.argtypes = [ctypes.c_void_p, ctypes.c_uint32]


def _addr(selector, scope=GLOBAL, element=MAIN):
    return ca.AudioObjectPropertyAddress(selector, scope, element)


def _get(obj, selector, scope=GLOBAL, element=MAIN, size=1024):
    """(error, bytes) from one property, or (error, None)."""
    err, got, data = ca.AudioObjectGetPropertyData(obj, _addr(selector, scope, element), 0, objc.NULL, size, None)
    return err, (data[:got] if err == 0 and got else None)


def _set(obj, selector, value, scope=GLOBAL, element=MAIN):
    return ca.AudioObjectSetPropertyData(obj, _addr(selector, scope, element), 0, objc.NULL, len(value), value) == 0


def _name(obj):
    err, data = _get(obj, ca.kAudioObjectPropertyName, size=256)
    if err or not data or len(data) < 8:
        return ""
    return _cf.CFStringGetCStringPtr(struct.unpack("<Q", data[:8])[0], UTF8) or b""


def devices():
    """[(id, name, is_input)] for every audio device, in Core Audio's order."""
    err, data = _get(ca.kAudioObjectSystemObject, ca.kAudioHardwarePropertyDevices)
    if err or not data:
        return []
    out = []
    for obj in struct.unpack(f"{len(data) // 4}I", data):
        name = _name(obj).decode("utf-8", "replace")
        is_input = ca.AudioObjectHasProperty(obj, _addr(MUTE, INPUT))
        out.append((obj, name, is_input))
    return out


def microphones():
    """Names to offer in the settings."""
    return sorted({name for _, name, is_input in devices() if is_input})


class Mic:
    """The configured input device by name, else the system default."""

    def __init__(self, name=""):
        self.name = (name or "").lower()

    def find(self):
        """(id, name) of the microphone to use, or (None, None)."""
        mics = [(obj, name) for obj, name, is_input in devices() if is_input]
        if self.name:
            return next(((obj, name) for obj, name in mics if self.name in name.lower()), (None, None))
        err, data = _get(ca.kAudioObjectSystemObject, ca.kAudioHardwarePropertyDefaultInputDevice, size=4)
        if err == 0 and data and len(data) >= 4:
            obj = struct.unpack("<I", data[:4])[0]
            return obj, _name(obj).decode("utf-8", "replace")
        return (mics[0] if mics else (None, None))

    def muted(self):
        obj, _ = self.find()
        if obj is None:
            return False
        err, data = _get(obj, MUTE, INPUT, size=4)
        return bool(err == 0 and data and struct.unpack("<I", data)[0])

    def set_muted(self, mute):
        """Mute or unmute the input device itself. False when Core Audio won't do it."""
        obj, _ = self.find()
        return obj is not None and _set(obj, MUTE, struct.pack("<I", 1 if mute else 0), INPUT)


def default_output():
    """Core Audio's id of the default output device, or None."""
    err, data = _get(ca.kAudioObjectSystemObject, ca.kAudioHardwarePropertyDefaultOutputDevice, size=4)
    if err == 0 and data and len(data) >= 4:
        return struct.unpack("<I", data[:4])[0]
    return None


def system_volume():
    """(percent, muted) of the default output, or (None, None). Read from Core Audio; the
    osascript below is only the fallback, as it starts a process on every poll."""
    dev = default_output()
    if dev is not None:
        err, data = _get(dev, MAST_VOLUME, OUTPUT, size=4)
        if err == 0 and data and len(data) >= 4:
            percent = round(struct.unpack("<f", data[:4])[0] * 100)
            err, data = _get(dev, MUTE, OUTPUT, size=4)
            muted = bool(err == 0 and data and struct.unpack("<I", data[:4])[0])
            return percent, muted
    r = subprocess.run(["osascript", "-e", "output volume of (get volume settings)"],
                       capture_output=True, timeout=5)
    if r.returncode:
        return None, None
    try:
        volume = int(r.stdout.decode().strip())
    except ValueError:
        return None, None
    r = subprocess.run(["osascript", "-e", "output muted of (get volume settings) as integer"],
                       capture_output=True, timeout=5)
    try:
        muted = bool(int(r.stdout.decode().strip()))
    except ValueError:
        muted = False
    return volume, muted


def set_system_volume(percent):
    subprocess.run(["osascript", "-e", f"set volume output volume {int(percent)}"],
                   capture_output=True, timeout=5, check=False)


def set_system_mute(mute):
    subprocess.run(["osascript", "-e", f"set volume output muted {'true' if mute else 'false'}"],
                   capture_output=True, timeout=5, check=False)
