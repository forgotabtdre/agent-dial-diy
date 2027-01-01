"""Writing the firmware, with a stand-in for esptool: python bridge/test_flash.py"""
import hashlib
import json
import logging
import sys
import tempfile
from pathlib import Path

import flash

logging.disable()            # the failures below are made up
image = bytearray(b"\xff" * 0x200000)
image[0] = 0xE9
image[0x8000:0x8002] = b"\xaa\x50"
image[0xE000:0xE004] = b"boot"
image[0x10000:0x20010] = b"\x01" * 0x10010
image[0x10100:0x1010F] = b"agent-dial 5.11"

fresh, kept = flash.parts(bytes(image), False), flash.parts(bytes(image), True)
assert [(a, len(d)) for a, d in fresh] == [(0, 0x21000)]             # whole sectors, without the empty rest
assert [(a, len(d)) for a, d in kept] == [(0, 0x9000), (0xE000, 0x13000)]
assert not any(a < flash.SAVED[1] and a + len(d) > flash.SAVED[0] for a, d in kept)      # Wi-Fi and pairing untouched
for bad in b"", b"\xe9", bytes(0x10000):
    try:
        flash.parts(bad, False)
        raise SystemExit("a damaged image was accepted")
    except RuntimeError:
        pass
assert "nothing was changed" in flash.explain("Failed to connect to ESP32-S3: No serial data received.")
assert flash.older("5.9", "5.10") and not flash.older("5.11", "5.11") and not flash.older("", "5.11")

FAKE = r'''
import json, sys
from pathlib import Path
here = Path(__file__).parent
args = sys.argv[1:]
with open(here / "calls", "a") as f:
    f.write(json.dumps(args) + "\n")
mode = (here / "mode").read_text()
if mode == "busy":
    sys.exit(print("A fatal error occurred: Could not open COM3, the port is busy or doesn't exist.") or 2)
if mode == "other chip":
    sys.exit(print("A fatal error occurred: This chip is ESP32-C6, not ESP32-S3. Wrong --chip argument?") or 2)
if "flash-id" in args:
    print("Features:  Wi-Fi, BT 5 (LE), Embedded PSRAM " + ("2MB" if mode == "small" else "8MB") + " (AP_3v3)\nDetected flash size: 16MB")
else:
    todo = args[args.index("write-flash") + 1:]
    for at, file in zip(todo[::2], todo[1::2]):
        size = len(Path(file).read_bytes())
        for n in 0, 50, 100:
            print(f"Writing at 0x{int(at, 16) + size * n // 100:08x} [====>   ] {n:5.1f}% {size * n // 100}/{size} bytes...")
    if mode == "unplugged":
        sys.exit(1)
'''


def refused(fn, words):
    try:
        fn()
    except RuntimeError as e:
        assert words in str(e), e
    else:
        raise SystemExit(f"should have been refused: {words}")


with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    (folder / "esptool.py").write_text(FAKE)
    (folder / "image.bin").write_bytes(image)
    flash.TOOL, flash.IMAGE = [sys.executable, str(folder / "esptool.py")], folder / "image.bin"
    flash.version.cache_clear()
    assert flash.version() == "5.11"
    mode, seen = (folder / "mode").write_text, []
    mode("ok")
    flash.check("COM3")
    flash.write("COM3", bytes(image), True, seen.append)
    assert seen == sorted(seen) and seen[0] == 0 and seen[-1] == 100, seen
    call = json.loads((folder / "calls").read_text().splitlines()[-1])
    assert call[:4] == ["--chip", "esp32s3", "--port", "COM3"] and call[7::2] == ["0x0", "0xe000"], call
    mode("busy"), refused(lambda: flash.check("COM3"), "USB port")
    mode("other chip"), refused(lambda: flash.check("COM3"), "isn't a CrowPanel")
    mode("small"), refused(lambda: flash.check("COM3"), "isn't a CrowPanel")
    mode("unplugged"), refused(lambda: flash.write("COM3", bytes(image), False, seen.append), "Flashing failed")

    # The maker's firmware is only used if it is exactly the file it should be
    flash.STOCK = (folder / "image.bin").as_uri()
    refused(flash.stock, "verification failed")
    flash.STOCK_SHA256 = hashlib.sha256(image).hexdigest()
    assert flash.stock() == bytes(image)
    flash.STOCK = (folder / "missing").as_uri()
    refused(flash.stock, "download failed")
print("ok")
