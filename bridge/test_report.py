"""What a report for a public issue may and may not hold: python bridge/test_report.py"""
import logging
import tempfile
from pathlib import Path

import report

PRIVATE = ("Fix the login page", "sam@studio", "192.168.1.20", "AA:BB:CC:00:11:22", "rm -rf build", "Yeti Nano", "Sam Doe", "hunter2", "secret.example")
log = logging.getLogger("agent-dial")
logging.getLogger().setLevel(logging.INFO)

with tempfile.TemporaryDirectory() as folder:
    file = Path(folder) / "report.log"
    h = report.handler(file)
    logging.getLogger().addHandler(h)
    log.info("%s: %s %s", "sam@studio", "Herdr", "connected")
    log.info("auto-approved for %s: %s", "Fix the login page", "rm -rf build")
    log.info("dial connected over %s (%s)", "Wi-Fi", "192.168.1.20")
    log.info("dial connected over %s (%s)", "USB", "COM3")
    log.info("dial: %s", {"e": "wifi", "ok": 1, "ip": "192.168.1.20"})
    log.info("%s limit is %d%% used", "Weekly", 91.0)
    log.info("setting %s: %s", "microphone", "Yeti Nano")
    log.info("setting %s: %s", "chimes", (True, ["22:00", "08:00"]))
    log.info("speech model ready in %.1fs", 2.34)
    log.error("microphone failed: %s", ValueError("No input device matching 'Yeti Nano' [PaErrorCode -9996]"))
    log.error("esptool failed (%s):\n%s", 2, report.fine("MAC: aa:bb:cc:00:11:22\nAA:BB:CC:00:11:22 192.168.1.20 C:\\Users\\Sam Doe\\x.bin\nport is busy"))
    logging.getLogger("other").warning("token hunter2 for %s", "secret.example")
    try:
        open("/home/Sam Doe/hunter2/secret.example")
    except OSError:
        log.exception("window: %s", "Fix the login page")
    text = report.write([("Dial", "ready, USB"), ("Path", "C:\\Users\\Sam Doe\\file")], file)
    for word in PRIVATE:
        assert word.lower() not in text.lower(), f"{word} got into the report:\n{text}"
    for word in ("Herdr connected", "over USB (COM3)", "ready in 2.3s", "91% used", "22:00", "ValueError -9996", "port is busy",
                 "FileNotFoundError 2", "test_report.py:", "- Dial: ready, USB"):
        assert word in text, f"{word} is missing:\n{text}"
    for _ in range(6000):
        log.info("firmware written")
    text = report.write([], file)
    assert len(text) < 40_000 and text.count("```") == 2             # fits in an issue
    logging.getLogger().removeHandler(h)
    h.close()
print("ok")
