"""Puts the firmware that comes with the app on the dial.

The writing is done by Espressif's esptool, run as a program of its own.
"""
import logging
import re
import subprocess
import sys
import tempfile
import threading
from functools import lru_cache
from pathlib import Path

log = logging.getLogger("agent-dial")
FROZEN = getattr(sys, "frozen", False)
if FROZEN:                                   # put there by package.ps1
    IMAGE, TOOL = Path(sys._MEIPASS) / "flash/agent-dial-firmware.bin", [str(Path(sys._MEIPASS) / "flash/esptool.exe")]
else:                                        # put there by build.ps1
    IMAGE = Path(__file__).parents[1] / "firmware/build/agent_dial.ino.merged.bin"
    TOOL = [sys.executable, "-m", "esptool"]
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


def older(has, new):
    number = lambda v: tuple(map(int, v.split(".")))
    return bool(has and new) and number(has) < number(new)


def parts(image, keep):
    """[(address, bytes)] to write. With keep, what the dial has saved is left as it is."""
    if image[:1] != b"\xe9" or image[0x8000:0x8002] != b"\xaa\x50":
        raise RuntimeError("The firmware file is damaged. Install Agent Dial again.")
    end = -(-len(image.rstrip(b"\xff")) // SECTOR) * SECTOR          # the rest is empty
    spans = [(0, SAVED[0]), (SAVED[1], end)] if keep else [(0, end)]
    return [(a, image[a:b]) for a, b in spans]


def explain(said):
    if "ould not open" in said:
        return "Another program is using the dial, or it was unplugged. Close that program and try again."
    if "This chip is" in said:
        return "That board isn't the dial, so nothing was written to it."
    return "The firmware wasn't written completely. Unplug the dial, plug it back in and try again."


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
        log.error("esptool failed (%s):\n%s", code, said)
        raise RuntimeError(explain(said))
    return said


def check(port):
    """Raise unless this board has the dial's chip and memory. Changes nothing on it."""
    said = esptool(port, "flash-id")
    if "PSRAM 8MB" not in said or not re.search(r"flash size: 16MB", said):
        log.error("not the dial:\n%s", said)
        raise RuntimeError("That board isn't the dial, so nothing was written to it.")


def write(port, keep, percent):
    """Write the firmware. esptool checks each part after writing it, then restarts the dial."""
    todo = parts(IMAGE.read_bytes(), keep)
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
