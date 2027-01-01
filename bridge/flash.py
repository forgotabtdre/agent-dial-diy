"""Puts the firmware that comes with the app on the dial, or the maker's own back.

The writing is done by Espressif's esptool, run as a program of its own.
"""
import hashlib
import http.client
import logging
import re
import subprocess
import sys
import tempfile
import threading
import urllib.request
from functools import lru_cache
from pathlib import Path

from report import fine

log = logging.getLogger("agent-dial")
FROZEN = getattr(sys, "frozen", False)
if FROZEN:                                   # put there by package.ps1 or package-mac.sh
    IMAGE = Path(sys._MEIPASS) / "flash/agent-dial-firmware.bin"
    TOOL = [str(Path(sys._MEIPASS) / "flash" / ("esptool" if sys.platform == "darwin" else "esptool.exe"))]
else:                                        # put there by build.ps1
    IMAGE = Path(__file__).parents[1] / "firmware/build/agent_dial.ino.merged.bin"
    TOOL = [sys.executable, "-m", "esptool"]
# Elecrow's own file, from the version of their repository this was checked against. It has no license, so it isn't included.
STOCK = ("https://raw.githubusercontent.com/Elecrow-RD/CrowPanel-1.46inch-HMI-ESP32-Rotary-Display/"
         "67bd5959f2fed1d1ca54aac636f1564dd148b311/factory_firmware/firmware/RotaryScreen_1_46_ESP32S3_16MB_merged.bin")
STOCK_SHA256 = "a19d0791915d7bf4e098c4388c402b202f067aa18c66ec787de13995972835cd"
SAVED = 0x9000, 0xE000       # the dial's own settings: Wi-Fi, pairing and which way up
SECTOR = 4096
LIMIT_S = 180
PERCENT = re.compile(r"Writing at 0x([0-9a-f]+).*?([\d.]+)%")


@lru_cache
def version():
    """The version of the firmware that comes with the app, or "" without one."""
    try:
        found = re.search(rb"agent-dial (\d+\.\d+)", IMAGE.read_bytes())
    except OSError:
        return ""
    return found[1].decode() if found else ""


def stock():
    """The firmware the dial came with."""
    try:
        with urllib.request.urlopen(STOCK, timeout=20) as r:
            image = r.read(1 << 25)
    except (OSError, http.client.HTTPException) as e:
        log.error("stock firmware: %s", e)
        raise RuntimeError("Stock firmware download failed. The dial wasn't changed. Check your internet connection and try again.") from None
    if hashlib.sha256(image).hexdigest() != STOCK_SHA256:
        raise RuntimeError("Stock firmware verification failed. The dial wasn't changed. Try again later.")
    return image


def older(has, new):
    number = lambda v: tuple(map(int, v.split(".")))
    return bool(has and new) and number(has) < number(new)


def parts(image, keep):
    """[(address, bytes)] to write. With keep, what the dial has saved is left as it is."""
    if image[:1] != b"\xe9" or image[0x8000:0x8002] != b"\xaa\x50":
        raise RuntimeError("The firmware file is damaged. Reinstall Agent Dial.")
    end = -(-len(image.rstrip(b"\xff")) // SECTOR) * SECTOR          # the rest is empty
    spans = [(0, SAVED[0]), (SAVED[1], end)] if keep else [(0, end)]
    return [(a, image[a:b]) for a, b in spans]


def explain(said):
    if "ould not open" in said:
        return "Can't open the USB port. Close other programs that use the dial, check the cable and try again."
    if "Failed to connect" in said:
        return "The dial isn't responding, so nothing was changed. Unplug it, plug it back in and try again."
    if "This chip is" in said:
        return "Flashing canceled. The selected board isn't a CrowPanel 1.46\" dial."
    return "Flashing failed. Unplug the dial, plug it back in and try again."


def esptool(port, *args, heard=lambda line: None):
    """Run it and return what it said."""
    p = subprocess.Popen([*TOOL, "--chip", "esp32s3", "--port", port, "--baud", "921600", *args], stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    stop, lines = threading.Timer(LIMIT_S, p.kill), []
    stop.start()
    try:
        for line in p.stdout:
            if not PERCENT.search(line):
                lines.append(line.rstrip())
            heard(line)
        code = p.wait()
    finally:
        stop.cancel()
    said = "\n".join(filter(None, lines))
    if code:
        log.error("esptool failed (%s):\n%s", code, fine(said))
        raise RuntimeError(explain(said))
    return said


def check(port):
    """Raise unless this board has the dial's chip and memory. Changes nothing on it."""
    said = esptool(port, "flash-id")
    if "PSRAM 8MB" not in said or not re.search(r"flash size: 16MB", said):
        log.error("not the dial:\n%s", fine(said))
        raise RuntimeError("Flashing canceled. The selected board isn't a CrowPanel 1.46\" dial.")


def write(port, image, keep, percent):
    """Write this firmware. esptool checks each part after writing it, then restarts the dial."""
    todo = parts(image, keep)
    total = sum(len(data) for _, data in todo)

    def heard(line):
        if m := PERCENT.search(line):
            at, before = int(m[1], 16), 0
            for start, data in todo:
                if start <= at <= start + len(data):
                    percent(int((before + len(data) * float(m[2]) / 100) * 100 / total))
                    break
                before += len(data)

    with tempfile.TemporaryDirectory(prefix="agent-dial-") as folder:
        args = []
        for start, data in todo:
            file = Path(folder) / f"{start:x}.bin"
            file.write_bytes(data)
            args += [hex(start), str(file)]
        esptool(port, "write-flash", *args, heard=heard)
