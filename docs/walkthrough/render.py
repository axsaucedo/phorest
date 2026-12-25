"""Makes the pictures of WALKTHROUGH.md: .venv/bin/python docs/walkthrough/render.py

It builds the demo world, opens one zsh in a pseudo terminal, types the tour into it from the first step to the last, and
draws what is on the terminal after each. Every line it types has to stand in WALKTHROUGH.md, so the text cannot drift
away from the pictures. The home folder is that of the demo, which only makes the paths shorter.
"""

import copy
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "check"))
import lib
from picture import svg
from screen import DOWN, ENTER, ESCAPE, Terminal

DEMO = ROOT / "tmp/demo"
SIZE = 110, 30
PROMPT = "demo % "
text = (ROOT / "WALKTHROUGH.md").read_text()


class Tour(Terminal):
    def quiet(self):
        """Reads until nothing has changed for a moment."""
        while self.read(0.6):
            pass

    def picture(self, name):
        self.quiet()
        s = copy.copy(self.screen)
        # A command does not fill the terminal. The empty lines below it say nothing.
        s.lines = max(i for i, l in enumerate(s.display) if l.strip()) + 1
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

    def open(self):
        """The screen draws over what was there, as pyte knows only one."""
        self.press("\x0c")
        self.quiet()
        self.press("wtt", ENTER)
        self.until("on disk")
        self.until(lambda: "reading" not in self.text())


def tour(t):
    t.quiet()
    t.open()
    t.picture("01-screen")

    t.press("?"), t.until("leaves")
    t.picture("02-keys")
    t.press(ESCAPE), t.gone("leaves")

    t.press("/", *"pay"), t.until("1 of 8")
    t.picture("03-filter")
    t.press(ENTER)
    t.until(t.at_prompt)
    t.type("git branch --show-current")
    t.picture("04-enter")

    t.open()
    t.select("payment")
    t.press("d"), t.until("pay with a card")
    t.picture("05-diff")
    t.press(ESCAPE), t.gone("pay with a card")

    t.press("x"), t.until("remove payment")
    t.press("y"), t.until("stays where it is")
    t.picture("06-refused")
    t.press(ESCAPE), t.gone("stays where it is"), t.press("q")
    t.until(t.at_prompt)

    t.type("wtt list --size")
    t.picture("07-list")

    t.type("wtt new coupons")
    t.type("wtt go coup", clear=False)
    t.type("git status", clear=False)
    t.picture("08-new")

    t.type("wtt go dark")
    t.type("git branch --show-current", clear=False)
    t.type("wtt go ar", clear=False)
    t.picture("09-go")

    t.type("wtt diff payment")
    t.picture("10-diff")

    t.type("(wtt go robot && exec sleep 600) &")
    t.type("wtt remove robot-arm --force", clear=False)
    t.type("kill %1", clear=False)
    t.picture("11-busy")

    t.type("wtt remove payment")
    t.type("wtt remove payment --force", clear=False)
    t.type("wtt trash", clear=False)
    t.picture("12-trash")
    t.type("wtt restore payment")
    t.type("git -C $WTT_ROOT/shop/.github/worktrees/payment status --short --ignored", clear=False)
    t.picture("13-restore")

    t.type("wtt clean")
    t.type("wtt clean --yes", clear=False)
    t.picture("14-clean")

    t.type("wtt update")
    t.picture("15-update")

    t.type("wtt land receipts")
    t.type("git -C $WTT_ROOT/shop --no-pager log --graph --oneline -5", clear=False)
    t.picture("16-land")

    t.type("wtt list --json | python3 -m json.tool | head -24")
    t.picture("17-json")

    t.type("(unset PH_PANE; wtt list)")
    t.type("NO_COLOR=1 wtt list", clear=False)
    t.picture("18-colours")


def main():
    subprocess.run(["sh", HERE / "demo.sh"], check=True, env=lib.ENV | {"HOME": "/nowhere"})
    code = DEMO / "Programming"
    # As in a ph pane, but there is no ph to ask, so no agent has a state.
    env = {k: v for k, v in lib.ENV.items() if not k.startswith("GIT_")}
    env |= {"HOME": str(DEMO), "PATH": f"{ROOT}/target/release:{env['PATH']}", "TMPDIR": "/tmp", "PH_PANE": "x", "PS1": PROMPT.replace("%", "%%")}
    env |= {"GIT_CONFIG_GLOBAL": "/dev/null", "COLORTERM": "truecolor", "ZDOTDIR": str(DEMO)}
    lib.ENV = env
    with Tour(code, "/bin/zsh", "-f", "-i", size=SIZE, cwd=code / "shop", env={}) as t:
        t.quiet()
        t.type('eval "$(wtt shell)"')
        try:
            tour(t)
        finally:
            t.press("\x04")


main()
