"""A report to paste into a public GitHub issue.

It never reads the normal log, which names agents, machines and commands. It has a log of its own, in which every value
is hidden unless it is known to be harmless: a number, a word from KNOWN, or text marked with fine().
"""
import logging
import re
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

HIDDEN = "[hidden]"
KNOWN = {"", "cw", "ccw", "down", "up", "hold", "click", "next", "prev", "online", "offline", "This computer", "this computer", "Herdr", "T3 Code", "Claude Code", "Codex", "connected", "not reachable", "USB", "Wi-Fi", "ON", "off",
         "keeping the dial's settings", "from scratch", "from Elecrow", "muted", "open, but it is silent",
         "base.en", "small.en", "medium.en", "robot", "cat", "bunny", "ghost"}
PLAIN = re.compile(r"\d+(\.\d+)?|\d\d:\d\d|COM\d+|[A-Z][A-Za-z]*(Error|Exception|Expired|Timeout|Refused|Reset|Closed)")
SCRUB = ((re.compile(r"\b[0-9a-f]{2}([:-][0-9a-f]{2}){5,7}\b", re.I), "[address]"),
         (re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b"), "[address]"),
         (re.compile(r"[\w.+-]+@[\w-]+[\w.-]*"), HIDDEN),
         (re.compile(r"(?i)([a-z]:[\\/]+users[\\/]+|/home/|/Users/)[^\\/\r\n]+"), r"\1[you]"))
LOG_CHARS = 30_000           # an issue holds 65,536


class fine(str):
    """Text from a program that says nothing about the person, such as esptool."""


def scrub(text):
    for pattern, instead in SCRUB:
        text = pattern.sub(instead, text)
    return text


def safe(value):
    if value is None or isinstance(value, (bool, int, float, fine)):
        return value
    if isinstance(value, BaseException):         # its message may name a file or a machine
        code = getattr(value, "winerror", None) or getattr(value, "errno", None) or re.search(r"PaErrorCode (-?\d+)", str(value))
        return type(value).__name__ + (f" {code if isinstance(code, int) else code[1]}" if code else "")
    if isinstance(value, dict):
        return {k: safe(v) for k, v in value.items() if re.fullmatch(r"\w{1,16}", str(k))}
    if isinstance(value, (list, tuple)):
        return [safe(v) for v in value]
    return value if isinstance(value, str) and (value in KNOWN or PLAIN.fullmatch(value)) else HIDDEN


class Formatter(logging.Formatter):
    def format(self, record):
        head = f"{self.formatTime(record, '%m-%d %H:%M:%S')} {record.levelname[0]} "
        if record.name != "agent-dial":          # another library's own words
            return f"{head}{record.name}: {HIDDEN}"
        args = record.args
        said = record.msg % (safe(args) if isinstance(args, dict) else tuple(map(safe, args))) if args else str(record.msg)
        if record.exc_info and record.exc_info[0]:
            kind, error, trace = record.exc_info
            said += "".join(f"\n    {Path(f.filename).name}:{f.lineno} {f.name}" for f in traceback.extract_tb(trace)) + f"\n    {safe(error)}"
        return head + scrub(said)


def handler(file):
    h = RotatingFileHandler(file, maxBytes=200_000, backupCount=1, encoding="utf-8")
    h.setFormatter(Formatter())
    return h


def write(facts, log_file):
    """The whole report, as Markdown. facts is [(name, value)] and may only hold what is safe to show."""
    lines = []
    for file in (Path(f"{log_file}.1"), Path(log_file)):
        if file.exists():
            lines += file.read_text("utf-8", "replace").splitlines()
    kept, size = [], 0
    for line in reversed(lines):
        size += len(line) + 1
        if size > LOG_CHARS:
            break
        kept.append(line.replace("```", "'''"))
    return "\n".join(["**What happened?**", "", "(Describe the problem here.)", "", "**What did you expect instead?**", "", "",
                      "<details><summary>Details from Agent Dial</summary>", "", *(f"- {k}: {scrub(str(v))}" for k, v in facts), "",
                      "```text", *(reversed(kept)), "```", "", "</details>", ""])
