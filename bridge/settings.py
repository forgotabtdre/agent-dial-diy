"""The settings offered in the window."""
import sys
import winreg
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
ON_OFF = (("On", True), ("Off", False))
# One setting for what config.json keeps as several.
APPS = {"Herdr": "local_herdr", "T3 Code": "t3_code", "Claude Code": "claude_code", "Codex": "codex"}
PAIRS = {"apps": tuple(APPS.values()), "chimes": ("sounds", "quiet_hours"), "mascot": ("pet", "pet_style")}
STYLES = ("robot", "cat", "bunny", "ghost")          # in the firmware's order


def read(cfg, key):
    if key in ("chimes", "mascot") and not cfg[PAIRS[key][0]]:
        return False, None
    return tuple(cfg[k] for k in PAIRS[key]) if key in PAIRS else cfg[key]


def parts(key, value):
    """What to write to config.json for a setting."""
    if key in ("chimes", "mascot") and not value[0]:
        return {PAIRS[key][0]: False}        # the quiet hours or style are kept
    return dict(zip(PAIRS[key], value)) if key in PAIRS else {key: value}


def starts_with_windows():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return bool(winreg.QueryValueEx(k, "Agent Dial")[0])
    except FileNotFoundError:
        return False


def start_with_windows(on):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            script = "" if getattr(sys, "frozen", False) else f' "{Path(__file__).with_name("agent_dial.py")}"'
            exe = sys.executable if not script else Path(sys.executable).with_name("pythonw.exe")
            winreg.SetValueEx(k, "Agent Dial", 0, winreg.REG_SZ, f'"{exe}"{script}')
        elif starts_with_windows():
            winreg.DeleteValue(k, "Agent Dial")


def clock(t):
    h = int(t[:2])
    return f"{h % 12 or 12}{'' if t[3:] == '00' else t[2:]} {'PM' if h > 11 else 'AM'}"


def listing(app):
    """[(key, label, ((text, value), ...)), ...] as it applies right now."""
    quiet = lambda *h: (quiet_text(h), (True, list(h)))
    night = lambda *h: (span(h), list(h))
    out = [
        ("chimes", "Agent sounds", (("Off", (False, None)), ("Always", (True, None)), quiet("21:00", "07:00"),
                                    quiet("22:00", "08:00"), quiet("23:00", "07:00"), quiet("00:00", "08:00"))),
        ("confirm_before_send", "Confirm prompts", ON_OFF),
        ("microphone", "Microphone", (("Windows default", ""), *((m, m) for m in app.voice.microphones()))),
        ("whisper_model", "Speech model", (("Fast", "base.en"), ("Standard", "small.en"), ("Accurate", "medium.en"))),
        ("home_after_s", "Return to Agents", (("Never", 0), ("10 seconds", 10), ("20 seconds", 20),
                                              ("30 seconds", 30), ("1 minute", 60))),
        ("mascot", "Mascot", (("Off", (False, None)), *((s.title(), (True, s)) for s in STYLES))),
        ("rotation", "Screen rotation", tuple((f"{d} degrees", d) for d in (0, 90, 180, 270))),
        ("lights_off", "Night mode", (("Off", None), night("21:00", "07:00"), night("22:00", "08:00"),
                                      night("23:00", "07:00"), night("00:00", "08:00"), ("Lights always off", True))),
    ]
    if app.sensor:
        out.append(("sleep_after_absent_s", "Sleep when away", (("30 seconds", 30), ("1 minute", 60),
                                                                ("5 minutes", 300), ("15 minutes", 900))))
    here = [a for a in APPS if a in app.installed or app.cfg["remotes"] and a in ("Herdr", "T3 Code")]
    if len(here) > 1:
        out.insert(0, ("apps", "Show agents from", (("Everything", (True,) * len(APPS)),
                                                    *((f"{a} only", tuple(b == a for b in APPS)) for a in here))))
    if "T3 Code" in app.installed:
        out.insert(3, ("usage_warning", "Usage warning", (("Off", 0), ("At 75%", 75), ("At 90%", 90), ("At 95%", 95))))
    out.append(("start_with_windows", "Start with Windows", ON_OFF))
    return [(key, label, with_current(key, choices, app.setting(key))) for key, label, choices in out]


def span(hours):
    return f"{clock(hours[0])} - {clock(hours[1])}"


def quiet_text(hours):
    return f"Quiet {span(hours)}"


def with_current(key, choices, now):
    """A value typed into config.json is kept as a choice of its own."""
    if key == "microphone":      # config.json may hold just part of the name
        full = next((v for _, v in choices if now and now.lower() in v.lower()), None)
        if full:
            return tuple((t, now if v == full else v) for t, v in choices)
    if any(v == now and type(v) is type(now) for _, v in choices):
        return choices
    text = quiet_text(now[1]) if key == "chimes" else ", ".join(a for a, on in zip(APPS, now) if on) or "Nothing" if key == "apps" else span(now) if key == "lights_off" else str(now)
    return (*choices, (text, now))
