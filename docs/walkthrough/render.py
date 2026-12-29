"""Makes the pictures of WALKTHROUGH.md and the films of README.md: .venv/bin/python docs/walkthrough/render.py [NAME ...]

It builds the demo world, opens one zsh in a pseudo terminal, types the tour into it from the first step to the last, and
draws what is on the terminal after each. Every line it types has to stand in WALKTHROUGH.md, so the text cannot drift
away from the pictures. With names it writes only those. The home folder is that of the demo, which only makes the paths shorter.

A film is the same with one picture for each step, in one SVG that shows them one after the other, without JavaScript.
Some commands print whole paths, so run this in a clone whose path may be seen.
"""

import copy
import html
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
from picture import NAMED, H, W, svg
from screen import ENTER, ESCAPE, Terminal

DEMO = ROOT / "tmp/demo"
SIZE = 110, 30
PROMPT = "demo % "
text = (ROOT / "WALKTHROUGH.md").read_text()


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

    def type(self, line, clear=True, before=None):
        """Types a command and waits for the next prompt. `before` is called when it is typed and not yet run."""
        assert line in text or before, f"not in WALKTHROUGH.md: {line}"
        if clear:
            self.press("\x0c")
            self.quiet()
        start = len(self.raw)
        self.press(line)
        if before:
            self.quiet(), before()
        self.press(ENTER)
        self.until(lambda: b"\n" in self.raw[start:] and self.at_prompt())
        self.quiet()

    def begin(self):
        """The first line of every block, and an empty terminal after it."""
        self.type("demo")
        self.press("\x0c")
        self.quiet()

    def open(self, line="phorest"):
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

    t.open("phorest && git branch --show-current")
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
        ("07-list", "phorest list --size"),
        ("08-new", "phorest new coupons", "phorest go coup", "git status"),
        ("09-go", "phorest go dark", "git branch --show-current", "phorest go ar"),
        ("10-diff", "phorest go dark", "phorest diff payment"),
        ("11-busy", "phorest go robot", "sleep 600 &", "phorest go dark", "phorest remove factory/robot-arm --force", "kill $!"),
        ("12-trash", "phorest remove payment", "phorest remove payment --force", "phorest trash"),
        ("13-restore", "phorest restore payment", "phorest go payment", "git status --short --ignored"),
        ("14-clean", "phorest clean", "phorest clean --yes"),
        ("15-update", "phorest update"),
        ("16-land", "phorest land receipts", "git --no-pager log --graph --oneline -5"),
        ("17-json", "phorest list --json | python3 -m json.tool | head -24"),
        ("18-colours", "(unset PH_PANE; phorest list)", "NO_COLOR=1 phorest list"),
    ):
        t.begin()
        for line in lines:
            t.type(line, clear=False)
        t.picture(name)


def line(s, y):
    """One line of the terminal as SVG. Letters of one colour share a text, and each still has its own place."""
    ink = lambda c, plain: plain if c == "default" else NAMED.get(c.removeprefix("bright")) or f"#{c}"
    ground, letters, run, wide = [], [], None, False
    for x in range(s.columns):
        c = s.buffer[y][x]
        if c.bg != "default":
            if ground and ground[-1][0] == ink(c.bg, "") and ground[-1][2] == x:
                ground[-1][2] = x + 1
            else:
                ground.append([ink(c.bg, ""), x, x + 1])
        if c.data.strip():
            kind = ink(c.fg, "#e5e5e5"), c.bold
            # A short gap stays in the text as spaces, so that a viewer that does not place each letter still reads it.
            if not run or run[0] != kind or x - run[3] > 3 or wide:
                letters.append(run := [kind, [], [], x])
            for at in range(run[3], x + 1):
                run[1].append(str(at * W)), run[2].append(c.data if at == x else " ")
            run[3] = x + 1
        wide = c.data == ""
    if not s.cursor.hidden and s.cursor.y == y:
        ground.append(["#777", s.cursor.x, s.cursor.x + 1])
    out = [f'<rect x="{a * W}" width="{(b - a) * W + 0.5}" height="{H + 0.5}" fill="{f}"/>' for f, a, b in ground]
    for (fill, bold), xs, data, _ in letters:
        out.append(f'<text x="{" ".join(xs)}" y="14" fill="{fill}"{" font-weight=\"bold\"" if bold else ""}>{html.escape("".join(data))}</text>')
    return "".join(out)


class Film:
    """Pictures of one terminal, each with the keys and a sentence below it, and how long it stays."""

    def __init__(self, t):
        self.t, self.lines, self.shots = t, {}, []

    def shot(self, keys, label, seconds):
        self.t.quiet()
        s = self.t.screen
        self.shots.append(([self.lines.setdefault(line(s, y), len(self.lines)) for y in range(s.lines)], keys, label, seconds))

    def write(self, name):
        s = self.t.screen
        w, h, total, at = s.columns * W, s.lines * H, sum(x[3] for x in self.shots), 0
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w + 24}" height="{h + 58}" viewBox="-12 -12 {w + 24} {h + 58}">']
        out.append("<style>text{font:15px Menlo,monospace;white-space:pre}</style>")
        out.append(f'<rect x="-12" y="-12" width="100%" height="100%" fill="#0b0a10"/><rect x="-12" y="{h + 6}" width="100%" height="40" fill="#171320"/>')
        out.append("<defs>%s</defs>" % "".join(f'<g id="l{n}">{l}</g>' for l, n in self.lines.items()))
        for n, (ids, keys, label, seconds) in enumerate(self.shots):
            a, b, last = at / total, (at + seconds) / total, n == len(self.shots) - 1
            at += seconds
            values, times = ("visible;hidden", f"0;{b:.4f}") if n == 0 else ("hidden;visible", f"0;{a:.4f}") if last else ("hidden;visible;hidden", f"0;{a:.4f};{b:.4f}")
            # Where nothing moves, as in a picture of the page, the last one stays.
            out.append(f'<g visibility="{"visible" if last else "hidden"}"><animate attributeName="visibility" values="{values}" keyTimes="{times}" dur="{total:.2f}s" calcMode="discrete" repeatCount="indefinite"/>')
            out.extend(f'<use href="#l{i}" y="{y * H}"/>' for y, i in enumerate(ids) if i != self.lines.get(""))
            out.append(f'<text x="0" y="{h + 31}" fill="#ff4fd8" font-weight="bold">{html.escape(keys)}</text><text x="{w}" y="{h + 31}" fill="#e5e5e5" text-anchor="end">{html.escape(label)}</text></g>')
        (HERE.parent / f"{name}.svg").write_text("".join(out) + "</svg>")
        print(name, flush=True)


def film_screen(t):
    """The screen: look, see what one changed, be stopped, remove a finished one and bring it back."""
    f = Film(t)
    t.press("phorest"), f.shot("phorest", "in a shell", 1.2)
    t.press(ENTER), t.until("on disk"), t.until(lambda: "reading" not in t.text())
    f.shot("", "every worktree of every repository", 3.5)
    for _ in range(2):
        t.press("j"), f.shot("j", "j and k move", 0.7)
    t.press("d"), t.until("pay with a card")
    f.shot("d", "what payment changed since it left main", 4)
    t.press(ESCAPE), t.gone("pay with a card")
    t.press("x"), t.until("remove payment")
    f.shot("x", "it asks before it moves one to the trash", 3.5)
    t.press("y"), t.until("stays where it is")
    f.shot("y", "payment holds work that is nowhere else, so it stays", 4.5)
    t.press(ESCAPE), t.gone("stays where it is")
    for _ in range(2):
        t.press("k"), f.shot("k", "cart is merged into main", 0.7)
    t.press("x"), t.until("remove cart")
    f.shot("x", "nothing is in the way of removing cart", 3)
    t.press("y"), t.until(lambda: not t.line("cart", "merged"))
    f.shot("y", "it is in the trash, with its branch", 3.5)
    t.press("t"), t.until("trash: 1")
    f.shot("t", "the trash keeps it for 14 days", 3.5)
    t.press(ENTER), t.until("restore cart")
    f.shot("enter", "enter there asks to put it back", 3)
    t.press("y"), t.until(lambda: t.line("cart", "merged"))
    f.shot("y", "and cart is back as it was", 3.5)
    if "esc closes" in t.text():
        t.press(ESCAPE), t.gone("esc closes")
    f.shot("", "phorest: every git worktree, from one program", 4)
    t.leave()
    f.write("film")


def film_commands(t):
    """The same from the command line: clean up, look into the trash, restore, land."""
    f = Film(t)
    for command, label, seconds in (
        ("phorest list", "the same list as text, or with --json", 4),
        ("phorest clean", "what is finished, and what it keeps and why", 4.5),
        ("phorest clean --yes", "only now they go, to the trash", 4),
        ("phorest restore login", "a restore brings one back as it was", 3.5),
        ("phorest remove payment", "work that is only there stops a removal", 4.5),
        ("phorest land receipts", "a landing is a merge commit on main and a removal", 4.5),
        ("git --no-pager log --graph --oneline -4", "and nothing is ever pushed", 4.5),
    ):
        t.type(command, before=lambda: f.shot("", label, 1))
        f.shot("", label, seconds)
    f.write("film-commands")


FILMS = {"film": (film_screen, (100, 26)), "film-commands": (film_commands, (100, 22))}


def main():
    # As in a ph pane, but there is no ph to ask, so no agent has a state.
    world = lib.ENV | {"HOME": "/nowhere"}
    env = {k: v for k, v in lib.ENV.items() if not k.startswith("GIT_")}
    env |= {"HOME": str(DEMO), "TMPDIR": "/tmp", "PH_PANE": "x", "PS1": PROMPT.replace("%", "%%")}
    env |= {"GIT_CONFIG_GLOBAL": "/dev/null", "COLORTERM": "truecolor", "ZDOTDIR": str(DEMO)}
    lib.ENV = env
    names = sys.argv[1:]
    stories = [(tour, SIZE)] * (not names or any(n not in FILMS for n in names))
    stories += [story for name, story in FILMS.items() if name in (names or FILMS)]
    for story, size in stories:
        subprocess.run(["sh", HERE / "demo.sh"], check=True, env=world)
        with Tour(DEMO, "/bin/zsh", "-f", "-i", size=size, cwd=ROOT, env={}) as t:
            t.quiet()
            t.type("source docs/walkthrough/demo.zsh")
            t.type("demo")
            t.press("\x0c"), t.quiet()
            try:
                story(t)
            finally:
                t.press("\x04")


main()
