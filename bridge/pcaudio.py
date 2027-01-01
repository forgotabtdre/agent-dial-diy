"""Speaker volume and microphone mute, on one thread because Windows' COM requires it.

On macOS the same jobs go through plat_audio_mac (Core Audio) and osascript for the output."""
import logging
import os
import queue
import sys
import threading
import time

log = logging.getLogger("agent-dial")

IS_MAC = sys.platform == "darwin"


class PcAudio(threading.Thread):
    def __init__(self, microphone, on_change):
        super().__init__(daemon=True, name="audio")
        self.microphone, self.on_change = microphone.lower(), on_change
        self.volume, self.muted, self.mic_muted = 0, False, False
        self.jobs = queue.Queue()
        self.opened, self.talking = None, False       # a muted microphone opened for push to talk

    def use(self, microphone):
        self.microphone = microphone.lower()
        self.jobs.put(("look", None))

    def turn(self, step):
        self.jobs.put(("volume", step))

    def toggle_speaker(self):
        self.jobs.put(("speaker", None))

    def toggle_mic(self):
        self.jobs.put(("mic", None))

    def talk(self, on, silent=False):
        """Push to talk: open a muted microphone while on, and mute it again after.

        silent: it gives no sound at all, so it is muted even if the system says it isn't. Not while
        another program records, as noise suppression then makes a quiet room just as silent."""
        self.talking = on
        self.jobs.put(("talk", silent))

    def close(self):
        """Before the program ends: make sure a microphone it opened is muted again."""
        self.talk(False)
        until = time.time() + 2
        while self.opened and self.is_alive() and time.time() < until:
            time.sleep(0.02)

    if IS_MAC:
        def _mic(self):
            from plat_audio_mac import Mic
            if not hasattr(self, "_mic_obj"):
                self._mic_obj = Mic(self.microphone)
            self._mic_obj.name = self.microphone
            return self._mic_obj

        def run(self):
            from plat_audio_mac import system_volume, set_system_mute, set_system_volume
            while True:
                try:
                    job, arg = self.jobs.get(timeout=0.5)
                except queue.Empty:
                    job = arg = None
                try:
                    mic = self._mic()
                    if self.opened and not self.talking:       # first, and tried again until it works
                        mic.set_muted(True)
                        self.opened = False
                    if job == "volume":
                        volume, _ = system_volume()
                        if volume is not None:
                            set_system_volume(min(100, max(0, volume + arg)))
                    elif job == "speaker":
                        _, muted = system_volume()
                        set_system_mute(not muted)
                    elif job == "mic" and mic.find()[0] is not None:
                        mic.set_muted(not mic.muted())
                    elif job == "talk" and self.talking and mic.find()[0] is not None and not self.opened:
                        if mic.muted():
                            log.info("opening the microphone (it is muted)")
                            mic.set_muted(False)
                            self.opened = True
                    volume, muted = system_volume()
                    now = (volume if volume is not None else self.volume, bool(muted), mic.muted())
                except Exception as e:
                    log.warning("audio control: %s", e)
                    time.sleep(1)
                    continue
                if now != (self.volume, self.muted, self.mic_muted):
                    self.volume, self.muted, self.mic_muted = now
                    self.on_change()

    else:
        # ---------------------------------------------------------------- Windows

        def shared(self):
            """Whether another program is using the microphone, such as a call."""
            from pycaw.pycaw import AudioUtilities, IAudioSessionControl2
            for d in AudioUtilities.GetAllDevices():
                if d.id != self.mic_id:
                    continue
                sessions = d.AudioSessionManager.GetSessionEnumerator()
                for i in range(sessions.GetCount()):
                    s = sessions.GetSession(i).QueryInterface(IAudioSessionControl2)
                    if s.GetState() == 1 and s.GetProcessId() != os.getpid():      # 1: recording now
                        return True
            return False

        def endpoints(self):
            """Current default speaker, and the microphone the dial records from."""
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            from comtypes import CLSCTX_ALL
            speaker = AudioUtilities.GetSpeakers().EndpointVolume
            if self.microphone:
                for d in AudioUtilities.GetAllDevices():
                    # Capture endpoints have ids starting {0.0.1.
                    if (d.id.startswith("{0.0.1.") and "Active" in str(d.state)
                            and self.microphone in (d.FriendlyName or "").lower()):
                        self.mic_id = d.id
                        return speaker, d.EndpointVolume
            raw = AudioUtilities.GetMicrophone()
            self.mic_id = raw.GetId() if raw else None
            mic = raw.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None).QueryInterface(IAudioEndpointVolume) \
                if raw else None
            return speaker, mic

        def run(self):
            import comtypes
            comtypes.CoInitialize()
            speaker = mic = None
            found = 0
            while True:
                try:
                    job, arg = self.jobs.get(timeout=0.5)
                except queue.Empty:
                    job = arg = None
                try:
                    if self.opened and not self.talking:       # first, and tried again until it works
                        self.opened.SetMute(True, None)
                        self.opened = None
                    if speaker is None or job == "look" or time.time() - found > 10:   # follow device changes
                        speaker, mic = self.endpoints()
                        found = time.time()
                    if job == "volume":
                        level = round(speaker.GetMasterVolumeLevelScalar() * 100) + arg
                        speaker.SetMasterVolumeLevelScalar(min(100, max(0, level)) / 100, None)
                    elif job == "speaker":
                        speaker.SetMute(not speaker.GetMute(), None)
                    elif job == "mic" and mic:
                        mic.SetMute(not mic.GetMute(), None)
                    elif job == "talk" and self.talking and mic and not self.opened and (mic.GetMute() or arg and not self.shared()):
                        log.info("opening the microphone (Windows says %s)", "muted" if mic.GetMute() else "open, but it is silent")
                        self.opened = mic
                        mic.SetMute(True, None)        # Windows ignores "unmute" when it thinks it already is
                        mic.SetMute(False, None)
                    now = (round(speaker.GetMasterVolumeLevelScalar() * 100), bool(speaker.GetMute()),
                           bool(mic.GetMute()) if mic else False)
                except Exception as e:
                    if speaker is not None:
                        log.warning("audio control: %s", e)
                    speaker = None
                    time.sleep(1)
                    continue
                if now != (self.volume, self.muted, self.mic_muted):
                    self.volume, self.muted, self.mic_muted = now
                    self.on_change()