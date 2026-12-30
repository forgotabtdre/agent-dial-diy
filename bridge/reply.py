"""An agent's last reply, tidied for a small round screen."""
import re
import textwrap

from question import ANSI, RULE

BULLET = re.compile(r"^[\u23fa\u25cf\u2022]\s+(.*)$")             # Claude Code and Codex start a message so
TOOL = re.compile(r"^[A-Z]\w*( [A-Z]\w*)?\(|^(Ran|Read|Edited|Explored|Searched|Wrote|Updated|Added)\b")
END = re.compile(r"^\s*[\u23bf\u276f\u203a>\u273b\u2722\u2733\u2736\u273d\u2590\u256d\u2570]")
WIDTH, LINES, PAGES = 20, 5, 10


def from_screen(screen):
    """The last message on an agent's terminal, or "" when none is recognisable."""
    lines = [ANSI.sub("", l).rstrip() for l in screen.splitlines()]
    for start in range(len(lines) - 1, -1, -1):
        m = BULLET.match(lines[start].strip())
        if not m or TOOL.match(m[1]):
            continue
        out = [m[1]]
        for line in lines[start + 1:]:
            if END.match(line) or RULE.match(line) or BULLET.match(line.strip()):
                break
            out.append(line.strip())
        return "\n".join(out).strip()
    return ""


def tidy(text):
    text = re.sub(r"```.*?(```|$)", " (code) ", text, flags=re.S)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\s*([-:| ]{3,})$", "", text, flags=re.M)       # table rules
    text = re.sub(r"^\s*(#+|[-*]|>)\s+", "", text, flags=re.M)
    return " ".join(re.sub(r"[*`]|__", "", text).replace("|", " ").split())


def pages(text):
    lines = textwrap.wrap(tidy(text), WIDTH)
    out = [" ".join(lines[i:i + LINES]) for i in range(0, len(lines), LINES)]
    if len(out) > PAGES:
        out = out[:PAGES]
        out[-1] += "..."
    return out
