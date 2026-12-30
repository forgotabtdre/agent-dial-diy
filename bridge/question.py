"""Find a numbered question on an agent's screen."""
import re
from dataclasses import dataclass

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
BORDER = re.compile(r"[\u2500-\u259f|]+")
RULE = re.compile(r"^\W*[\u2500\u2501\u2550]{6,}\W*$")     # a dialog's top edge
OPTION = re.compile(r"^[^\w]{0,4}([1-9])[.)]\s+(\S.*)$")
MAX_TEXT = 180


@dataclass(frozen=True)
class Question:
    text: str
    options: tuple     # ((digit, label), ...)
    clipped: bool
    full: str = ""      # all of the text above the options that was visible
    whole: bool = False  # nothing above the options is missing


def parse(screen):
    """The last 1..n menu on the screen, or None if there isn't a clear one.

    Only an unbroken menu starting at 1 counts, because the chosen digit is
    typed into the agent.
    """
    raw = [ANSI.sub("", l).strip() for l in screen.splitlines()]
    lines = [BORDER.sub(" ", l).strip() for l in raw]
    starts = [i for i, l in enumerate(lines) if (m := OPTION.match(l)) and m[1] == "1"]
    if not starts:
        return None
    first = starts[-1]
    options, gap, wraps = [], 0, False
    for line in lines[first:]:
        m = OPTION.match(line)
        if m and int(m[1]) == len(options) + 1:
            wraps = wraps or trailing if options else False
            options.append((m[1], m[2].strip()))
            trailing = False
            gap = 0
        elif m:
            return None
        else:
            gap += 1             # wrapped label, description or blank
            trailing = trailing or bool(line)
            if gap > 3:
                break
    if not 2 <= len(options) <= 7:
        return None
    above, whole = [], False
    for i in range(first - 1, max(-1, first - 25), -1):
        if RULE.match(raw[i]):
            whole = True         # reached the edge, so nothing is missing
            break
        if lines[i]:
            above.append(lines[i])
    text = re.sub(r"\s+", " ", " ".join(reversed(above)))
    clipped = wraps or not whole or len(text) > MAX_TEXT
    full = text
    if len(text) > MAX_TEXT:     # the question itself is nearest the options
        text = "..." + text[-MAX_TEXT:]
    return Question(text, tuple(options), clipped, full, whole)
