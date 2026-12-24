"""Intent 14: a few journeys on the screen, through a pseudo terminal. Judged by git and by stdout, not by looks."""
import fcntl, os, pty, re, select, struct, subprocess, termios, time

import lib
import lost
from lib import check, put, same, true

class Screen:
    """wtt with a terminal of its own. stdout is a pipe, as in a shell function that reads the path."""

    def __init__(self, world, *args, whole=False, **variables):
        self.master, self.side = pty.openpty()
        fcntl.ioctl(self.side, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 160, 0, 0))
        self.text = ""
        side = self.side

        def own_terminal():
            fcntl.ioctl(side, termios.TIOCSCTTY, 0)
        # A shell starts it, as in real life. The terminal is gone once its first program ends, so the shell notes the settings.
        self.notes = world.dir / "before", world.dir / "after"
        script = 'stty -g > "$1"; after=$2; shift 2; "$@"; code=$?; stty -g > "$after"; exit $code'
        self.p = subprocess.Popen(["/bin/sh", "-c", script, "sh", *self.notes, lib.WTT, *args], cwd=world.root, env=world.env(TERM="xterm-256color", **variables), stdin=side,
                                  stderr=side, stdout=side if whole else subprocess.PIPE, start_new_session=True, preexec_fn=own_terminal)
        world.procs.append(self.p)

    def read(self, seconds):
        """Takes what is drawn, so that the program never waits for us."""
        if select.select([self.master], [], [], seconds)[0]:
            self.text += os.read(self.master, 65536).decode("utf-8", "replace")

    def until(self, answer, what, limit=lib.LIMIT):
        end = time.time() + limit
        while not answer():
            self.read(0.1)
            if time.time() > end:
                raise lib.Wrong(f"{what}, not within {limit} s\n  seen: {self.plain()[-600:]!r}")

    def plain(self):
        return re.sub(r"\x1b(\[[0-9;?]*[ -/]*[@-~]|[()].|[=>78])", "", self.text)

    def shows(self, word):
        self.until(lambda: word in self.plain(), f"the screen shows {word}")

    def keys(self, text):
        for key in text:
            os.write(self.master, key.encode())
            self.settle()

    def settle(self, quiet=0.7):
        """Waits until nothing new is drawn for a moment."""
        seen, since, end = len(self.text), time.time(), time.time() + 10
        while time.time() < min(since + quiet, end):
            self.read(0.1)
            if len(self.text) != seen:
                seen, since = len(self.text), time.time()

    def ended(self):
        """Exit code and stdout, and the terminal must be as it was."""
        self.until(lambda: self.p.poll() is not None, "the program leaves")
        self.settle(0.2)
        out = self.p.stdout.read().decode() if self.p.stdout else ""
        # The kernel itself sets PENDIN, 0x20000000, when a program goes back from raw mode.
        old, new = (re.sub("lflag=([0-9a-f]+)", lambda m: f"lflag={int(m[1], 16) & ~0x20000000:x}", n.read_text()) for n in self.notes)
        same(new, old, "the settings of the terminal")
        same(self.text.count("\x1b[?1049h"), self.text.count("\x1b[?1049l"), "the other screen is left as often as entered")
        os.close(self.master)
        os.close(self.side)
        return self.p.returncode, out

@check("screen", "rule")
def filter_and_enter_print_the_path(world):
    r = world.repo()
    paths = {n: r.wt(n) for n in ("alpha", "beta", "gamma")}
    s = Screen(world)
    for n in paths:
        s.shows(n)
    s.keys("/beta\r")
    same(s.ended(), (0, f"{paths['beta']}\n"), "exit code and stdout")

@check("screen", "rule")
def escape_keeps_the_filter_then_clears_it_then_leaves(world):
    r = world.repo()
    paths = {n: r.wt(n) for n in ("alpha", "beta", "gamma")}
    s = Screen(world)
    s.shows("gamma")
    s.keys("/beta\x1b")
    s.keys("\r")
    same(s.ended(), (0, f"{paths['beta']}\n"), "Escape ends the typing, Enter goes to what the filter left")
    s = Screen(world)
    s.shows("gamma")
    s.keys("/beta\x1b\x1b")
    true(s.p.poll() is None, "two times Escape is not enough to leave")
    s.keys("\x1b")
    same(s.ended(), (0, ""), "the third Escape leaves")

@check("screen", "rule", "q", "Escape")
def leaving_changes_nothing(world, key):
    r = world.repo()
    r.wt("alpha")
    before = r.everything()
    s = Screen(world)
    s.shows("alpha")
    s.settle()
    s.keys({"q": "q", "Escape": "\x1b"}[key])
    same(s.ended(), (0, ""), "exit code and stdout")
    same(r.everything(), before, "looking changes nothing")

def leave(s):
    """A panel may still be open, so q is pressed until the program ends."""
    for _ in range(3):
        if s.p.poll() is None:
            s.keys("q")
    same(s.ended(), (0, ""), "exit code and stdout")

@check("screen", "rule")
def a_removal_and_its_restore(world):
    """The whole journey: find it, change your mind, remove it, look in the trash, take it back."""
    r = world.repo()
    w = {n: r.merged(n) for n in ("alpha", "beta", "gamma")}["beta"]
    before = r.everything()
    s = Screen(world)
    s.shows("gamma")
    s.settle()
    s.keys("/beta\x1b")
    s.keys("x")
    s.settle(2)
    same(r.everything(), before, "x alone changes nothing")
    s.keys("n")
    same(r.everything(), before, "another key than y changes nothing")
    s.keys("x")
    s.keys("y")
    s.until(lambda: not w.exists() and "refs/heads/beta" not in r.refs(), "y removes the worktree and its branch")
    s.settle()
    s.keys("\x1b")
    trashed = r.everything()
    s.keys("t")
    s.settle()
    s.keys("\r")
    same(r.everything(), trashed, "Enter in the trash asks first")
    s.keys("y")
    s.until(lambda: w.exists() and "refs/heads/beta" in r.refs(), "y puts it back")
    s.settle()
    leave(s)
    same(r.everything(), before, "the repository after the journey")

@check("screen", "rule")
def remove_never_forces(world):
    r = world.repo()
    put(r.wt("alpha") / ".env", "test value\n")
    before = r.everything()
    s = Screen(world)
    s.shows("alpha")
    s.settle()
    s.keys("xy")
    s.settle(2)
    same(r.everything(), before, "a blocked worktree stays")
    leave(s)

# Copied from ADR-002, which has them from phactory's source.
GLOW, GROUND = (184, 44, 255), (55, 13, 77)

def colours(text):
    return {tuple(map(int, c)) for c in re.findall(r"[34]8[;:]2[;:]+(\d+)[;:](\d+)[;:](\d+)", text)}

def near(c):
    return any(max(abs(a - b) for a, b in zip(c, neon)) <= 10 for neon in (GLOW, GROUND))

def drawn(world, command, **variables):
    s = Screen(world, *command, whole=True, **variables)
    if not command:
        s.shows("alpha")
        s.keys("j")
        s.keys("q")
    same(s.ended()[0], 0, f"the exit code of {command or 'the screen'}")
    return s.text

DRAWN = {"the screen": [], "list": ["list"], "diff": ["diff", "alpha"], "trash": ["trash"], "clean": ["clean"]}

@check("look", "published", *DRAWN)
def neon_only_in_a_ph_pane(world, what):
    """phactory's shader lights exactly two colours, so nothing else may come near them."""
    r = world.repo()
    r.merged("alpha")
    r.wt("beta", own=True)
    if what == "trash":
        world.wtt("remove", "beta", "--force")
    inside, outside = colours(drawn(world, DRAWN[what], PH_PANE="1")), colours(drawn(world, DRAWN[what]))
    true(GLOW in inside, "in a ph pane something glows", inside)
    same({c for c in inside if near(c)} - {GLOW, GROUND}, set(), "colours close to the neon ones")
    true(outside, "outside of ph there are colours too")
    same({c for c in outside if near(c)}, set(), "neon colours outside of ph")

@check("look", "rule", "list", "diff", "trash", "clean")
def plain_means_plain(world, what):
    r = world.repo()
    r.merged("alpha")
    if what == "trash":
        world.wtt("remove", r.wt("beta"))
    world.extra = {"PH_PANE": "1", "TERM": "xterm-256color"}
    for flags in ([], ["--json"]):
        code, out, err = world.run([lib.WTT, *DRAWN[what], *flags])
        same((code, "\x1b" in out + err), (0, False), f"piped {flags}: exit code, and an escape byte in {out + err}")
    true("\x1b" not in drawn(world, DRAWN[what], NO_COLOR="1"), "NO_COLOR=1 on a terminal gives no escape byte")
    true("\x1b" not in drawn(world, [*DRAWN[what], "--json"]), "--json on a terminal gives no escape byte")
