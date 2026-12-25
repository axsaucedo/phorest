"""Makes the pictures of WALKTHROUGH.md: ROOT/.venv/bin/python ROOT/docs/walkthrough/render.py [NAME ...]

It builds the demo world, opens one zsh in a pseudo terminal, types the tour into it from the first step to the last, and
draws what is on the terminal after each. Every line it types has to stand in WALKTHROUGH.md, so the text cannot drift
away from the pictures. With names it writes only those. The home folder is that of the demo, which only makes the paths shorter.
"""

import copy
import subprocess
import sys
import time
from pathlib import Path

import pyte

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "check"))
import lib
from picture import svg
from screen import ENTER, ESCAPE, Terminal

DEMO = ROOT / "tmp/demo"
SIZE = 110, 30
PROMPT = "demo % "
# The text names the checkout on the Mac of the owner. This script may run in another one.
text = (ROOT / "WALKTHROUGH.md").read_text().replace("worktree-tool", str(ROOT))


class Real(pyte.Screen):
    """Gives back what was there before a program took the other screen, as a real terminal does."""

    def set_mode(self, *modes, **kw):
        if 1049 in modes:
            self.kept = copy.deepcopy(self.buffer), copy.copy(self.cursor)
            self.erase_in_display(2)
        super().set_mode(*modes, **kw)

    def reset_mode(self, *modes, **kw):
        super().reset_mode(*modes, **kw)
        if 1049 in modes:
            self.buffer, self.cursor = self.kept
            self.dirty.update(range(self.lines))


class Tour(Terminal):
    def __init__(self, *a, size, **kw):
        super().__init__(*a, size=size, **kw)
        self.screen = Real(*size)
        self.stream = pyte.ByteStream(self.screen)

    def quiet(self):
        """Reads until nothing has changed for a moment."""
        while self.read(0.6):
            pass

    def picture(self, name):
        self.quiet()
        s = copy.copy(self.screen)
        # A command does not fill the terminal. The empty lines below it say nothing.
        s.lines = max(i for i, l in enumerate(s.display) if l.strip()) + 1
        if name in (sys.argv[1:] or [name]):
            (HERE / f"{name}.svg").write_text(svg(s))
            print(name, flush=True)

    def at_prompt(self):
        return self.screen.display[self.screen.cursor.y].rstrip() == PROMPT.rstrip()

    def type(self, line, clear=True):
        """Types a command and waits for the next prompt."""
        assert line in text, f"not in WALKTHROUGH.md: {line}"
        if clear:
            self.press("\x0c")
            self.quiet()
        start = len(self.raw)
        self.press(line, ENTER)
        self.until(lambda: b"\n" in self.raw[start:] and self.at_prompt())
        self.quiet()

    def begin(self):
        """The first line of every block, and an empty terminal after it."""
        self.type(f"source {HERE}/demo.zsh")
        self.press("\x0c")
        self.quiet()

    def open(self, line="wtt"):
        self.begin()
        assert line in text, f"not in WALKTHROUGH.md: {line}"
        self.press(line, ENTER)
        self.until("on disk")
        self.until(lambda: "reading" not in self.text())

    def leave(self):
        self.press("q")
        self.until(self.at_prompt)


def tour(t):
    t.open()
    t.picture("01-screen")
    t.press("?"), t.until("leaves")
    t.picture("02-keys")
    t.press(ESCAPE), t.gone("leaves"), t.leave()

    t.open()
    t.press("/", *"pay"), t.until("1 of 8")
    t.picture("03-filter")
    t.press(ENTER), t.until(t.at_prompt)

    t.open("wtt && git branch --show-current")
    t.press("/", *"pay"), t.until("1 of 8"), t.press(ENTER)
    t.until(t.at_prompt)
    t.picture("04-enter")

    t.open()
    t.select("payment")
    t.press("d"), t.until("pay with a card")
    t.picture("05-diff")
    t.press(ESCAPE), t.gone("pay with a card")
    t.press("x"), t.until("remove payment")
    t.press("y"), t.until("stays where it is")
    t.picture("06-refused")
    t.press(ESCAPE), t.gone("stays where it is"), t.leave()

    for name, *lines in (
        ("07-list", "wtt list --size"),
        ("08-new", "wtt new coupons", "wtt go coup", "git status"),
        ("09-go", "wtt go dark", "git branch --show-current", "wtt go ar"),
        ("10-diff", "wtt go dark", "wtt diff payment"),
        ("11-busy", "wtt go robot", "sleep 600 &", "wtt go dark", "wtt remove robot-arm --force", "kill $!"),
        ("12-trash", "wtt remove payment", "wtt remove payment --force", "wtt trash"),
        ("13-restore", "wtt restore payment", "wtt go payment", "git status --short --ignored"),
        ("14-clean", "wtt clean", "wtt clean --yes"),
        ("15-update", "wtt update"),
        ("16-land", "wtt land receipts", "git --no-pager log --graph --oneline -5"),
        ("17-json", "wtt list --json | python3 -m json.tool | head -24"),
        ("18-colours", "(unset PH_PANE; wtt list)", "NO_COLOR=1 wtt list"),
    ):
        t.begin()
        for line in lines:
            t.type(line, clear=False)
        t.picture(name)


def main():
    subprocess.run(["sh", HERE / "demo.sh"], check=True, env=lib.ENV | {"HOME": "/nowhere"})
    # As in a ph pane, but there is no ph to ask, so no agent has a state.
    env = {k: v for k, v in lib.ENV.items() if not k.startswith("GIT_")}
    env |= {"HOME": str(DEMO), "TMPDIR": "/tmp", "PH_PANE": "x", "PS1": PROMPT.replace("%", "%%")}
    env |= {"GIT_CONFIG_GLOBAL": "/dev/null", "COLORTERM": "truecolor", "ZDOTDIR": str(DEMO)}
    lib.ENV = env
    with Tour(DEMO, "/bin/zsh", "-f", "-i", size=SIZE, cwd="/", env={}) as t:
        t.quiet()
        try:
            tour(t)
        finally:
            t.press("\x04")


main()
