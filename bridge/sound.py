"""Short chimes through the computer's speakers, on Windows with winsound and on macOS with afplay."""
import io
import logging
import os
import subprocess
import tempfile
import threading
import time
import wave

import numpy as np

RATE = 44100
NOTES = {"needs you": (659.3, 880.0), "done": (784.0, 523.3),
         "limit": (587.3, 587.3)}        # rising asks, falling is finished, level is a usage limit
log = logging.getLogger("agent-dial")


def chime(notes):
    out = np.zeros(int(RATE * 0.75))
    for i, hz in enumerate(notes):
        t = np.arange(int(RATE * 0.6)) / RATE
        tone = (np.sin(2 * np.pi * hz * t) + 0.25 * np.sin(4 * np.pi * hz * t)) * np.exp(-t * 7) * np.minimum(t * 200, 1)
        at = int(RATE * 0.14 * i)
        out[at:at + len(tone)] += tone
    data = io.BytesIO()
    with wave.open(data, "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", ""))
        w.writeframes((out / np.abs(out).max() * 0.35 * 32767).astype("<i2").tobytes())
    return data.getvalue()


def quiet(hours, now=None):
    """hours is ["22:00", "08:00"] or null."""
    if not hours:
        return False
    now, (start, end) = now or time.strftime("%H:%M"), hours
    return start <= now < end if start <= end else now >= start or now < end


class Chimes:
    def __init__(self, hours):
        self.hours, self.last = hours, 0
        self.sounds = {k: chime(v) for k, v in NOTES.items()}

    def play(self, kind):
        if quiet(self.hours) or time.time() - self.last < 2:
            return
        self.last = time.time()
        threading.Thread(target=self._run, args=(kind,), daemon=True).start()

    def _run(self, kind):
        try:
            if os.name == "nt":
                import winsound
                winsound.PlaySound(self.sounds[kind], winsound.SND_MEMORY | winsound.SND_NODEFAULT)
            else:
                with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
                    f.write(self.sounds[kind])
                    name = f.name
                try:
                    subprocess.run(["afplay", name], capture_output=True, timeout=5, check=False)
                finally:
                    os.unlink(name)
        except Exception as e:
            log.warning("no sound: %s", e)