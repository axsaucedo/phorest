"""Intent 14: a few journeys on the screen, through a pseudo terminal. Judged by git and by stdout, not by looks."""
import fcntl, os, pty, re, select, signal, struct, subprocess, termios, time

import lib
import lost
from lib import check, put, same, true

SEQUENCE = re.compile(r"\x1b\[([0-9:;?<>=]*)[ -/]*([@-~])|\x1b[()].|\x1b[=>78]|([\r\n\b])|([^\x00-\x1f\x7f])")

def cells(text):
    """What a terminal shows after this text: place to character and style. Only what a list drawn line by line needs."""
    shown, y, x, style = {}, 0, 0, {}
    for m in SEQUENCE.finditer(text):
        args, end, move, char = m.groups()
        if char:
            shown[y, x] = char, tuple(sorted(style.items()))
            x += 1
        elif move:
            y, x = (y + 1, x) if move == "\n" else (y, 0 if move == "\r" else max(0, x - 1))
        elif end and not args.startswith(("?", "<", ">", "=")):
            n = [int(a or 0) for a in re.split("[;:]", args)]
            one = max(1, n[0])
            if end in "Hf":
                y, x = one - 1, max(1, n[1] if len(n) > 1 else 1) - 1
            elif end in "ABCDEFGd":
                y = {"A": max(0, y - one), "B": y + one, "E": y + one, "F": max(0, y - one), "d": one - 1}.get(end, y)
                x = {"C": x + one, "D": max(0, x - one), "E": 0, "F": 0, "G": one - 1}.get(end, x)
            elif end in "JK":
                gone = {0: lambda p: p >= (y, x), 1: lambda p: p <= (y, x), 2: lambda p: True}.get(n[0], lambda p: True)
                shown = {p: c for p, c in shown.items() if not gone(p) or end == "K" and p[0] != y}
            elif end == "m":
                while n:
                    code = n.pop(0)
                    if code == 0:
                        style = {}
                    elif code in (38, 48):
                        size = 4 if n[:1] == [2] else 2
                        style[code], n = tuple(n[:size]), n[size:]
                    elif code in (39, 49):
                        style.pop(code - 1, None)
                    elif 21 < code < 30:
                        style = {k: v for k, v in style.items() if k not in {22: (1, 2)}.get(code, (code - 20,))}
                    else:
                        style[48 if code // 10 in (4, 10) else 38 if code > 29 else code] = code
    return {p: c for p, c in shown.items() if c[0] != " " or c[1]}

class Screen:
    """phorest with a terminal of its own. stdout is a pipe, as in a shell function that reads the path."""

    def __init__(self, world, *args, whole=False, size=(40, 160), **variables):
        self.master, self.side = pty.openpty()
        self.resize(*size)
        self.text = ""
        side = self.side

        def own_terminal():
            fcntl.ioctl(side, termios.TIOCSCTTY, 0)
        # A shell starts it, as in real life. The terminal is gone once its first program ends, so the shell notes the settings.
        self.notes = world.dir / "before", world.dir / "after"
        script = 'stty -g > "$1"; after=$2; shift 2; "$@"; code=$?; stty -g > "$after"; exit $code'
        self.p = subprocess.Popen(["/bin/sh", "-c", script, "sh", *self.notes, lib.PHOREST, *args], cwd=world.root, env=world.env(TERM="xterm-256color", **variables), stdin=side,
                                  stderr=side, stdout=side if whole else subprocess.PIPE, start_new_session=True, preexec_fn=own_terminal)
        world.procs.append(self.p)

    def resize(self, rows, columns):
        """The kernel tells the program with SIGWINCH, as a real terminal window does."""
        fcntl.ioctl(self.side, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))

    def read(self, seconds):
        """Takes what is drawn, so that the program never waits for us."""
        if select.select([self.master], [], [], seconds)[0]:
            self.text += os.read(self.master, 65536).decode("utf-8", "replace")

    def until(self, answer, what, limit=lib.LIMIT):
        end = time.time() + limit
        while not answer():
            self.read(0.1)
            if time.time() > end:
                raise lib.Wrong(f"{what}, not within {limit} s\n  seen: {self.words()[-900:]!r}")

    def words(self, since=0):
        """The text on the screen now, or what was drawn on an empty one since some moment."""
        lines = {}
        for (y, x), (char, _) in sorted(cells(self.text[since:]).items()):
            lines[y] = lines.get(y, "").ljust(x) + char
        return "\n".join(lines.values())

    def shows(self, *words, since=0, limit=lib.LIMIT):
        for word in words:
            self.until(lambda: word in self.words(since), f"the screen shows {word}", limit)

    def send(self, key):
        try:
            os.write(self.master, key.encode())
        except OSError:
            raise lib.Wrong(f"the program ended before the key {key!r}\n  seen: {self.text[-300:]!r}")

    def keys(self, keys):
        """A text key by key, or a list of keys, since an arrow is three bytes at once."""
        for key in keys:
            self.send(key)
            self.settle()

    def settle(self, quiet=0.7):
        """Waits until nothing new is drawn for a moment."""
        seen, since, end = len(self.text), time.time(), time.time() + 10
        while time.time() < min(since + quiet, end):
            self.read(0.1)
            if len(self.text) != seen:
                seen, since = len(self.text), time.time()

    def rest(self, seconds=2):
        """Waits until the program has written nothing for so long. What still loads may take a while."""
        end = time.time() + lib.LIMIT
        while time.time() < end:
            before, stop = len(self.text), time.time() + seconds
            while time.time() < stop and len(self.text) == before:
                self.read(0.05)
            if len(self.text) == before:
                return
        raise lib.Wrong(f"with no key pressed the program never stops writing for {seconds} s\n  seen: {self.text[-300:]!r}")

    def ended(self):
        """Exit code and stdout, and the terminal must be as it was."""
        self.until(lambda: self.p.poll() is not None, "the program leaves")
        self.settle(0.2)
        out = self.p.stdout.read().decode() if self.p.stdout else ""
        # The kernel itself sets PENDIN, 0x20000000, when a program goes back from raw mode.
        old, new = (re.sub("lflag=([0-9a-f]+)", lambda m: f"lflag={int(m[1], 16) & ~0x20000000:x}", n.read_text()) for n in self.notes)
        same(new, old, "the settings of the terminal")
        # Every private mode that was switched must end as it was: 25 is the cursor and 7 the line wrap, both are on before.
        modes = {n: way for m, way in re.findall(r"\x1b\[\?([\d;]+)([hl])", self.text) for n in m.split(";")}
        same({n: way for n, way in modes.items() if way != ("h" if n in ("7", "25") else "l")}, {}, "modes of the terminal that are left switched")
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
    """q closes what is open, and then the program. How many panels an action leaves open is not promised."""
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

def opened(world, *names, **more):
    s = Screen(world, **more)
    s.shows(*names)
    s.rest()
    return s

MOVES = {"j and k": ("j", "k"), "arrows": ("\x1b[B", "\x1b[A"), "C-j and C-k": ("\n", "\x0b")}

@check("screen", "rule", *MOVES)
def moving_with(world, keys):
    """The order of the list is not promised, only that down reaches all, up goes back and both stop at the ends."""
    r = world.repo()
    paths = {f"{r.wt(n)}\n" for n in ("alpha", "beta", "gamma")}
    down, up = MOVES[keys]
    reached = []
    for way in ((), (down,), (down, down), (up, down), (down, down, down, up)):
        s = opened(world, "alpha", "beta", "gamma")
        s.keys([*way, "\r"])
        code, out = s.ended()
        same(code, 0, "exit code")
        reached.append(out)
    same(set(reached[:3]), paths, "two steps down pass all three")
    same(reached[3:], [reached[1]] * 2, "up at the top and down at the bottom stay there, and a step back is the middle one")

@check("screen", "rule")
def a_letter_in_the_filter_is_no_command(world):
    r = world.repo()
    x, other = r.merged("xylo"), r.merged("other")
    before = r.everything()
    s = opened(world, "xylo", "other")
    s.keys("/xy")
    s.rest()
    same(r.everything(), before, "typing x and y in the filter removes nothing")
    s.keys("lo\r")
    same(s.ended(), (0, f"{x}\n"), "the filter found it")

@check("screen", "rule")
def new_from_the_screen(world):
    """The selected row is in the second repository, so the new one belongs there."""
    first, r = world.repo("bank"), world.repo("shop")
    r.wt("alpha")
    before, path = [first.everything(), r.everything()], r.path / ".github/worktrees/fresh"
    s = opened(world, "alpha")
    s.keys("nfresh\r")
    s.rest()
    same([first.everything(), r.everything()], before, "nothing is made before y")
    s.keys("y")
    s.until(lambda: "refs/heads/fresh" in r.refs() and (path / "a.txt").exists(), "y makes the worktree and its branch")
    s.rest()
    same(r.refs()["refs/heads/fresh"], r.refs()["refs/heads/main"], "the branch starts at main")
    same(r.git("status", "--porcelain", cwd=path), "", "the new worktree is clean")
    same(first.everything(), before[0], "the other repository")
    s.keys("\r")
    same(s.ended(), (0, f"{path}\n"), "the screen stayed with the new one selected, so Enter goes there")

@check("screen", "rule")
def new_with_a_taken_name(world):
    r = world.repo()
    r.wt("alpha", own=True)
    before = r.everything()
    s = opened(world, "alpha")
    s.keys("nalpha\ry")
    s.rest()
    same(r.everything(), before, "a branch that exists stays as it is")
    leave(s)

@check("screen", "rule")
def clean_from_the_screen(world):
    """Something new lies in one of the finished ones by the time of the y, so that one must stay."""
    r, w = lost.finished_mix(world)
    bank = world.repo("bank")
    far = bank.merged("far")
    before = [r.everything(), bank.everything()]
    s = opened(world, *w, "far")
    s.keys("c")
    s.rest()
    same([r.everything(), bank.everything()], before, "c alone changes nothing")
    put(w["plain"] / ".env", "test value\n")
    before = {n: r.state(p) for n, p in w.items() if n != "squashed"}
    s.keys("y")
    s.until(lambda: not w["squashed"].exists() and "refs/heads/squashed" not in r.refs(), "y removes the finished one")
    s.until(lambda: not far.exists() and "refs/heads/far" not in bank.refs(), "and the one in the other repository")
    s.rest()
    same({n: r.state(w[n]) for n in before}, before, "all others stay as they are")
    leave(s)

@check("screen", "live")
def land_the_filtered_one(world):
    """git log gives the parents. Only the row that the filter left may land."""
    r = world.repo()
    w = {n: r.wt(n, own=True) for n in ("alpha", "beta", "gamma")}
    old, tip = r.git("rev-parse", "main"), r.git("rev-parse", "beta")
    before = r.everything()
    s = opened(world, *w)
    s.keys("/beta\x1b")
    s.keys("l")
    s.rest()
    same(r.everything(), before, "l alone changes nothing")
    others = {n: r.state(w[n]) for n in ("alpha", "gamma")}
    s.keys("y")
    s.until(lambda: not w["beta"].exists() and "refs/heads/beta" not in r.refs(), "y lands and removes it")
    s.rest()
    same(r.git("log", "-1", "--format=%P", "main"), f"{old} {tip}", "the parents of main")
    same({n: r.state(w[n]) for n in others}, others, "the others stay as they are")
    leave(s)

@check("screen", "live")
def update_from_the_screen(world):
    """Somebody else pushes for real, and the remote itself says where main must be."""
    both, there = [world.repo("bank"), world.repo("shop")], []
    both[0].wt("alpha")
    for r in both:
        bare, other = r.origin()
        there.append(r.commit(other, far__txt="far\n"))
        r.git("push", "-q", "origin", "main", cwd=other)
        same(r.git("rev-parse", "main", cwd=bare), there[-1], "fixture: the remote has it")
    heads = lambda: [{k: v for k, v in r.refs().items() if k.startswith("refs/heads/")} for r in both]
    before = heads()
    s = opened(world, "alpha")
    s.keys("u")
    s.rest()
    same(heads(), before, "u alone moves no branch")
    s.keys("y")
    s.until(lambda: [h["refs/heads/main"] for h in heads()] == there, "y brings main of each repository to where its remote is")
    s.rest()
    same([r.git("status", "--porcelain") for r in both], ["", ""], "the main checkouts moved with it")
    leave(s)

@check("screen", "rule")
def the_diff_names_what_changed(world):
    r = world.repo()
    w = r.wt("alpha")
    r.commit(w, "a subject of its own", committed_here__txt="1\n")
    put(w / "not_committed.txt", "2\n")
    before = r.everything()
    s = opened(world, "alpha")
    s.keys("d")
    s.shows("committed_here.txt", "not_committed.txt")
    same(r.everything(), before, "a look changes nothing")
    s.keys("\x1b")
    true(s.p.poll() is None, "Escape closes the diff, not the program")
    s.keys("q")
    same(s.ended(), (0, ""), "exit code and stdout")

@check("screen", "rule")
def the_help_names_the_keys(world):
    world.repo().wt("alpha")
    s = opened(world, "alpha")
    s.keys("?")
    s.until(lambda: all(w in s.words().lower() for w in ("filter", "diff", "new", "remove", "clean", "land", "update", "trash")), "every action is named")
    s.keys("q")
    true(s.p.poll() is None, "q closes the help, not the program")
    s.keys("q")
    same(s.ended(), (0, ""), "exit code and stdout")

@check("screen", "rule", "with git", "by hand")
def a_worktree_vanishes_while_the_screen_is_open(world, how):
    r = world.repo()
    w = r.wt("alpha")
    s = opened(world, "alpha")
    if how == "with git":
        r.git("worktree", "remove", w)
        r.git("branch", "-D", "alpha")
    else:
        lost.folder_gone(r, w)
    before, seen = r.everything(), cells(s.text)
    for key in "\rxylyd":
        s.keys(key)
        s.rest()
        true(s.p.poll() is None, f"{key!r} on a worktree that is gone does not end the program", s.words())
        true(key != "\r" or cells(s.text) != seen, "Enter says that it is gone")
    same(r.everything(), before, "nothing else goes with it")
    leave(s)

BLOCKERS = {"ignored": (lost.ignored, ".env"), "changed": (lost.edited, "a.txt"), "untracked": (lost.untracked, "u.txt")}

@check("screen", "rule", *BLOCKERS)
def work_that_comes_while_it_asks(world, kind):
    """The question is on the screen when the work arrives. The answer must be the refusal, with the name."""
    r = world.repo()
    w = r.merged("alpha")
    s = opened(world, "alpha")
    s.keys("x")
    fill, name = BLOCKERS[kind]
    fill(r, w)
    before = r.everything()
    s.keys("y")
    s.shows(kind, name)
    s.rest()
    same(r.everything(), before, "it stays as it is")
    leave(s)

@check("screen", "rule")
def a_refusal_shows_all_its_blockers(world):
    r = world.repo()
    w = r.wt("alpha")
    for fill, _ in BLOCKERS.values():
        fill(r, w)
    before = r.everything()
    s = opened(world, "alpha")
    s.keys("xy")
    s.shows(*BLOCKERS, *(name for _, name in BLOCKERS.values()))
    same(r.everything(), before, "it stays as it is")
    leave(s)

@check("screen", "rule")
def a_resized_terminal(world):
    r = world.repo()
    names = ("alpha", "beta", "gamma")
    paths = {n: r.wt(n) for n in names}
    s = opened(world, *names)
    for size in ((12, 50), (3, 10), (1, 1), (2, 200), (40, 3)):
        s.resize(*size)
        s.settle()
        true(s.p.poll() is None, f"the program lives in {size}", s.text[-300:])
    since = len(s.text)
    s.resize(40, 160)
    s.shows(*names, since=since)
    s.keys("/gamma\r")
    same(s.ended(), (0, f"{paths['gamma']}\n"), "exit code and stdout")

@check("screen", "rule", (1, 1), (2, 12), (5, 20))
def a_very_small_terminal(world, size):
    r = world.repo()
    paths = {n: r.wt(n) for n in ("alpha", "beta")}
    s = Screen(world, size=size)
    s.until(lambda: s.text, "something is drawn")
    s.rest()
    s.keys("?\x1b/beta\r")
    same(s.ended(), (0, f"{paths['beta']}\n"), "exit code and stdout")

@check("screen", "rule", "Ctrl-C", "Ctrl-C while it asks", "SIGTERM", "SIGTERM while it asks")
def the_terminal_comes_back_after(world, what):
    r = world.repo()
    r.wt("alpha")
    before = r.everything()
    s = opened(world, "alpha")
    if "asks" in what:
        s.keys("x")
    if what.startswith("Ctrl-C"):
        s.keys("\x03")
    else:
        child = subprocess.run(["/usr/bin/pgrep", "-P", str(s.p.pid)], capture_output=True, text=True).stdout.split()
        assert len(child) == 1, f"fixture: one program below the shell, {child}"
        os.kill(int(child[0]), signal.SIGTERM)
    same(s.ended(), (130 if what.startswith("Ctrl-C") else 143, ""), "exit code and stdout")
    same(r.everything(), before, "nothing changed")

@check("screen", "rule")
def a_key_is_drawn_within_a_second_and_then_nothing_is(world):
    """The final picture is the one after two silent seconds. One second after the key it must be there already."""
    r = world.repo()
    for n in ("alpha", "beta", "gamma"):
        r.wt(n)
    s = opened(world, "alpha", "beta", "gamma")
    for key in "jk?":
        before, end = cells(s.text), time.time() + 1
        s.send(key)
        while time.time() < end:
            s.read(0.02)
        early = cells(s.text)
        true(early != before, f"{key} is seen within a second")
        s.rest()
        same(cells(s.text) == early, True, f"after {key} the picture is final within a second")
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
        world.phorest("remove", "beta", "--force")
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
        world.phorest("remove", r.wt("beta"))
    world.extra = {"PH_PANE": "1", "TERM": "xterm-256color"}
    for flags in ([], ["--json"]):
        code, out, err = world.run([lib.PHOREST, *DRAWN[what], *flags])
        same((code, "\x1b" in out + err), (0, False), f"piped {flags}: exit code, and an escape byte in {out + err}")
    true("\x1b" not in drawn(world, DRAWN[what], NO_COLOR="1"), "NO_COLOR=1 on a terminal gives no escape byte")
    true("\x1b" not in drawn(world, [*DRAWN[what], "--json"]), "--json on a terminal gives no escape byte")
