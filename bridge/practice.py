"""The setup guide's practice: the dial shows what to try, then an example of what it does.

Everything here is made up. While it runs, the app passes it the dial's events instead of acting on them, so nothing
is recorded, sent, answered or changed.
"""
import math

HOLD_S = 0.5
AGENTS, VOLUME, USAGE = 0, 1, 7         # page ids shared with the firmware
STEPS = (("turn", "Turn the knob to choose an agent.", 3.5),        # name, instruction, how long its example stays
         ("press", "Press the knob to read an agent's last reply.", 6),
         ("hold", "Hold the knob and talk. Let go to finish.", 9),
         ("swipe", "Swipe across the screen to change page.", 4))
DONE = "That's it! Now look at the app to see what the lights mean."
FAKE = (("Fix the login page", "Claude Code", "b"), ("Write tests", "Codex", "w"), ("Update the docs", "T3 Code", "d"))
REPLY = "This is an example reply. The work is finished, and all the tests pass."
PROMPT = "This is an example. You'll see your own words here."
PAGES = (AGENTS, USAGE, VOLUME)
MEANS = {"cw": "turn", "ccw": "turn", "next": "swipe", "prev": "swipe", "click": "press"}


class Practice:
    def __init__(self):
        self.at = 0                  # the step being tried; len(STEPS) when all are done
        self.example = False         # showing what it does, until this time
        self.until, self.down, self.chosen, self.page, self.sent = 0, None, 0, 0, False

    def view(self):
        """For the app's window."""
        return {"done": [name for name, *_ in STEPS[:self.at + self.example]], "example": self.example}

    def event(self, name, now):
        self.tick(now)
        if name == "down":
            self.down = now
        elif name == "up" and self.down is not None:
            held, self.down = now - self.down, None
            self.tried("hold" if held >= HOLD_S else "press", name, now)
        elif name in MEANS:
            self.tried(MEANS[name], name, now)

    def tried(self, what, event, now):
        if self.at == len(STEPS):
            return
        if self.example and what == self.following():      # no need to wait for the example to end
            self.advance()
        step, _, stay = STEPS[self.at]
        if step == "hold" and self.example and what == "press" and not self.sent:
            self.sent, self.until = True, now + 3          # pressing sends what was said
        elif what == step and not (self.example and what in ("press", "hold")):
            if what == "turn":
                self.chosen = (self.chosen + (1 if event == "cw" else -1)) % len(FAKE)
            elif what == "swipe":
                self.page = (self.page + (1 if event == "next" else -1)) % len(PAGES)
            self.example, self.until = True, now + stay    # turning or swiping on keeps it up

    def tick(self, now):
        holding = self.down is not None and now - self.down >= HOLD_S and self.following() == "hold"
        if self.example and (now >= self.until or holding):
            self.advance()

    def following(self):
        return STEPS[self.at + 1][0] if self.at + 1 < len(STEPS) else ""

    def advance(self):
        self.at, self.example, self.sent = self.at + 1, False, False

    def frame(self, now):
        """What to change in the dial's usual frame."""
        self.tick(now)
        agents = {"a": [[name, app, status, 0, ""] for name, app, status in FAKE], "sel": self.chosen,
                  "v": "idle", "txt": "", "rp": "", "opt": [], "pg": AGENTS, "dots": len(PAGES), "di": 0, "lvl": 0, "mm": False}
        step = STEPS[self.at][0] if self.at < len(STEPS) else ""
        if step == "hold" and not self.example and self.down is not None and now - self.down >= HOLD_S:
            return agents | {"v": "listen", "lvl": int(45 + 35 * math.sin(now * 9))}
        if not self.example:
            text, count = (STEPS[self.at][1], f"{self.at + 1} of {len(STEPS)}") if step else (DONE, "")
            return agents | {"a": [["Practice", "", "i", 0, ""]], "sel": 0, "v": "reply", "txt": text, "rp": count, "plain": True}
        if step == "press":
            return agents | {"v": "reply", "txt": REPLY, "rp": "Example"}
        if step == "hold":
            return agents | ({"v": "sent", "txt": "Only an example. Nothing was sent."} if self.sent else {"v": "confirm", "txt": PROMPT})
        if step == "swipe":
            return agents | {"pg": PAGES[self.page], "di": self.page, "vol": 40, "vm": False,
                             "us": ["5-hour limit", 35, "Resets in 2 h 10 min", "Weekly 20%", "Example"]}
        return agents
