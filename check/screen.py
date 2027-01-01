"""Phase 4: the screen. A person sits at a real pseudo terminal, and pyte says what is on it.

git and the files say what happened. ADR-002, "The screen" and "The look", says what is drawn.
"""

import fcntl
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import termios
import time
from pathlib import Path

import pyte

import lib
from effects import back, has_branch, trash, whole
from lib import check, commit, executable, git, place, repo, same, sleeper, worktree, write
from mainline import cloned, push

DOWN, ENTER, ESCAPE = "\x1b[B", "\r", "\x1b"
BAR = "▌"
FRAME_END = b"\x1b[?2026l"


class Terminal:
    """A terminal with a program in it, phorest if no other is named."""

    def __init__(self, p, *cmd, size=(100, 30), cwd=None, env=None):
        self.screen = pyte.Screen(*size)
        self.stream = pyte.ByteStream(self.screen)
        self.raw, self.rest, self.frames, self.film = b"", b"", 0, None
        self.main, self.side = pty.openpty()
        self.resize(*size, first=True)

        def own():
            os.setsid()
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        env = {**lib.ENV, "PHOREST_ROOT": str(p), "TERM": "xterm-256color", **(env or {})}
        self.p = subprocess.Popen(cmd or [lib.PHOREST], cwd=cwd or p, env=env, stdin=self.side, stdout=self.side, stderr=self.side, preexec_fn=own)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.p.poll() is None and self.p.kill()
        while self.p.poll() is None:  # a program does not end before somebody has read what it wrote
            self.read(0.05)
        os.close(self.main), os.close(self.side)

    def resize(self, columns, lines, first=False):
        fcntl.ioctl(self.side, termios.TIOCSWINSZ, struct.pack("HHHH", lines, columns, 0, 0))
        if not first:
            self.screen.resize(lines, columns)
            os.kill(self.p.pid, signal.SIGWINCH)

    def read(self, seconds):
        """Takes in what comes within this time, and says whether something came. `film` gets every whole frame."""
        if not select.select([self.main], [], [], seconds)[0]:
            return b""
        got = os.read(self.main, 65536)
        self.raw += got
        self.rest += got
        while FRAME_END in self.rest:
            frame, self.rest = self.rest.split(FRAME_END, 1)
            self.stream.feed(frame + FRAME_END)
            self.frames += 1
            if self.film is not None:
                self.film.append(self.look())
        if b"\x1b[?2026h" not in self.rest:  # not in the middle of a frame
            self.stream.feed(self.rest)
            self.rest = b""
        return got

    def look(self):
        """What is on the screen: for each line its cells as (letter, colour, ground)."""
        s = self.screen
        return [[(c.data, c.fg, c.bg) for c in (s.buffer[y][x] for x in range(s.columns))] for y in range(s.lines)]

    def text(self):
        return "\n".join(self.screen.display)

    def until(self, what, seconds=60):
        """Waits until this text is on the screen, or until this is true, and gives it back."""
        ask = what if callable(what) else lambda: what in self.text()
        end = time.time() + seconds
        while not (got := ask()):
            if time.time() > end or (self.p.poll() is not None and not self.read(0.2)):
                raise AssertionError(f"never came: {what}\n{self.text()}")
            self.read(0.1)
        return got

    def gone(self, text):
        self.until(lambda: text not in self.text())

    def press(self, *keys):
        for k in keys:
            os.write(self.main, k.encode())

    def line(self, *words):
        """The first line that has all of these words, or None."""
        return next((l for l in self.screen.display if all(w in l for w in words)), None)

    def selected(self):
        """The line with the bar."""
        return next((l.split(BAR, 1)[1] for l in self.screen.display if BAR in l), "")

    def select(self, name):
        """Moves until this one is selected. Its line is on the screen."""
        first = lambda l: l.lstrip("│▌ ").split(" ")[0]
        self.until(lambda: self.selected() and any(first(l) == name for l in self.screen.display))
        for _ in range(20):
            while self.read(0.25):  # the bar may be on its way
                pass
            lines = self.screen.display
            steps = [first(l) for l in lines].index(name) - next(y for y, l in enumerate(lines) if BAR in l)
            if not steps:
                break
            self.press(*("j" if steps > 0 else "k") * abs(steps))
        same(first(self.selected()), name)

    def end(self):
        """Waits for the program to leave, and gives its exit code."""
        end = time.time() + 60
        while self.p.poll() is None:
            assert time.time() < end, f"it does not leave\n{self.text()}"
            self.read(0.05)
        while self.read(0.05):
            pass
        return self.p.returncode


# A shell runs phorest, as at any prompt, and stty says what the terminal is like before and after.
SHELL = 'stty -g > "$1/before"; "$0" > "$1/out"; echo $? > "$1/code"; stty -g > "$1/after"'


class Prompt(Terminal):
    """phorest started by a shell that sends what it prints into a file."""

    def __init__(self, p, program=lib.PHOREST, **kw):
        self.notes = p.parent / f"{p.name}-notes"
        self.notes.mkdir(exist_ok=True)
        super().__init__(p, "/bin/sh", "-c", SHELL, program, self.notes, **kw)

    def left(self):
        """The exit code of phorest and what it printed, after a look at the terminal it leaves."""
        self.end()
        before, after, code, out = ((self.notes / n).read_text() for n in ("before", "after", "code", "out"))
        # macOS sets PENDIN by itself when a terminal goes back to whole lines, until somebody reads one.
        plain = lambda s: re.sub(r"lflag=(\w+)", lambda m: f"lflag={int(m[1], 16) & ~termios.PENDIN:x}", s)
        same(plain(after), plain(before), "the settings of the terminal")
        last = lambda mode: re.findall(rb"\x1b\[\?%d([hl])" % mode, self.raw)[-1]
        same([last(m) for m in (1049, 25, 7, 2004)], [b"l", b"h", b"h", b"l"], "the first screen, the cursor, the line wrap, plain pastes")
        return int(code), out


def squashed(r, name, branch):
    """A worktree whose two commits reached main as one."""
    w = worktree(r, name, "-b", branch)
    commit(w, f"{name}/form.txt", "one\ntwo\n", "a form to log in"), commit(w, f"{name}/use.txt", "it\n", "use the form")
    git(r, "merge", "-q", "--squash", branch), git(r, "commit", "-qm", f"{branch} as one")
    return w


# The real event


@check("live", "a person finds a worktree, sees its diff, is stopped by a program in it, ends that, removes it and gets it back")
def screen_event():
    p = place("screen_event")
    r = repo(p / "shop")
    worktree(r, "cart"), worktree(repo(p / "factory"), "belt")
    w = squashed(r, "login", "feat/login")
    before, tip = whole(r, w), git(r, "rev-parse", "feat/login")
    program = sleeper(w)
    try:
        with Prompt(p) as t:
            t.until(lambda: t.line("belt") and t.line("cart") and t.line("login"))
            t.press("/", "log")
            t.until(lambda: not t.line("belt") and not t.line("cart") and t.line("login", "squashed"))
            t.press(ESCAPE)
            t.press("d")
            for l in git(r, "log", "--format=%h %s", "main..feat/login").split("\n"):
                t.until(lambda: t.line(*l.split(" ", 1)))
            t.until("form.txt")
            t.press(ESCAPE)
            t.gone("form.txt")

            t.press("x")
            t.until(lambda: t.line("y", "remove") and "trash" in t.text())
            t.press("y"), t.until("stays where it is")
            t.until(lambda: t.line("busy", "sleep", str(program.pid)))
            assert w.is_dir() and has_branch(r, "feat/login")
            same(trash(p), [])
            t.press(ESCAPE)
            program.kill(), program.wait()

            t.press("x")
            t.until(lambda: t.line("y", "remove"))
            t.press("y")
            t.until(lambda: not w.exists() and not has_branch(r, "feat/login") and not t.line("squashed"))
            same([(x["path"], x["head"]) for x in trash(p)], [(str(w), tip)])

            t.press("t")
            t.until(lambda: t.line("feat/login"))
            t.press(ENTER)
            t.until(lambda: t.line("y", "restore"))
            t.press("y")
            t.until(lambda: "login" in t.selected() and "squashed" in t.selected())
            back(before, r, w)
            same(trash(p), [])
            t.press("q")
            same(t.left(), (0, ""))
    finally:
        program.kill(), program.wait()


@check("live", "the zsh function goes to the worktree that is chosen on the screen, and stays where it is when none is")
def screen_shell():
    p = place("screen_shell")
    w = worktree(repo(p / "r"), "with space", "-b", "ws")
    env = {"PATH": f"{lib.PHOREST.parent}:{lib.ENV['PATH']}"}
    for keys, want in {ENTER: f"[0] {w}", "q": f"[0] {p}", "\x03": f"[130] {p}"}.items():
        script = 'eval "$(command phorest shell)"\nphorest\nprint -r -- "[$?] $PWD"'
        with Terminal(p, "/bin/zsh", "-f", "-c", script, size=(250, 20), env=env) as t:
            t.until("with space")
            t.press(keys)
            t.end()
            after = t.raw.decode().rsplit("\x1b[?1049l", 1)[1]
            lines = re.sub(r"\x1b\[[0-9;?]*[a-z]", "", after).split()
            same(" ".join(lines), want, repr(keys))


# The list, and the ways to leave


@check("live", "the names are there before anything else is known, then the facts, and the sizes come last")
def screen_names_first():
    p = place("screen_names_first")
    r = repo(p / "r")
    for n in ("one", "two", "three"):
        commit(worktree(r, n), n)
    for name, path in {"lsof": "/usr/sbin/lsof", "du": "/usr/bin/du"}.items():
        executable(p / "bin" / name, f'#!/bin/sh\nsleep 1\nexec {path} "$@"\n')
    with Terminal(p, env={"PATH": f"{p}/bin:{lib.ENV['PATH']}"}) as t:
        t.until(lambda: all(t.line(n) for n in ("one", "two", "three")))
        assert not t.line("open") and not t.line("only here"), "names only"
        t.press("j")
        t.until(lambda: "three" in t.selected())  # by name: one, three, two
        assert not t.line("open"), "keys work before the answers are here"
        t.until(lambda: all(t.line(n, "open", "1 commit only here") for n in ("one", "two", "three")))
        size = subprocess.check_output(["/usr/bin/du", "-sk", r / ".github/worktrees/one"]).split()[0].decode()
        assert not t.line("one", f"{size}K"), "no size yet"
        t.until(lambda: all(t.line(n, f"{size}K") for n in ("one", "two", "three")))
        t.until(lambda: "reading" not in t.text())


@check("rule", "j and k, the arrows and C-j and C-k move the selection, and it stops at the ends")
def screen_moves():
    p = place("screen_moves")
    a, b = repo(p / "a"), repo(p / "b")
    worktree(a, "a1"), worktree(a, "a2"), worktree(b, "b1")
    with Terminal(p) as t:
        for down, up in (("j", "k"), ("\x1b[B", "\x1b[A"), ("\n", "\x0b"), ("\x1bOB", "\x1bOA")):
            t.until(lambda: "a1" in t.selected())
            for name in ("a2", "b1"):
                t.press(down), t.until(lambda: name in t.selected())
            t.press(down, down, up), t.until(lambda: "a2" in t.selected())
            t.press(up, up, up, up), t.until(lambda: "a1" in t.selected())


@check("live", "however the screen is left, the terminal is as it was, the exit code says how, and nothing is printed")
def screen_leaves():
    p = place("screen_leaves")
    worktree(repo(p / "r"), "w")
    signals = {signal.SIGTERM: 143, signal.SIGINT: 130, signal.SIGHUP: 129}
    for how, code in {"q": 0, ESCAPE: 0, "\x03": 130, **signals, "panic": 101}.items():
        copy = p / "bin/phorest"
        copy.parent.mkdir(exist_ok=True), shutil.copy(lib.PHOREST, copy)
        with Prompt(p, copy) as t:
            t.until(lambda: "w" in t.selected())
            if how == "panic":
                # The screen runs its own file again for a diff. Here it finds one that names a commit no git has, and it
                # panics while it draws that.
                t.until(lambda: "reading" not in t.text())
                copy.unlink(), executable(copy, '#!/bin/sh\necho \'{"base": "", "commits": [{"commit": "short", "subject": ""}], "files": []}\'\n'), t.press("d")
            else:
                phorest = int(subprocess.check_output(["/usr/bin/pgrep", "-P", str(t.p.pid)]))
                os.kill(phorest, how) if how in signals else t.press(how)
            same(t.left(), (code, ""), repr(how))
        if how == "panic":
            assert b"panicked" in t.raw


@check("rule", "without a terminal to read keys from there is no screen, but the usage")
def screen_script():
    p = place("screen_script")
    worktree(repo(p / "r"), "w")
    r = lib.phorest(p)
    same((r.returncode, r.stdout), (2, b""))
    assert b"usage" in r.stderr


@check("rule", "typing after / shows what holds the text in REPO/NAME or branch, in any case, and Enter goes to the selected one")
def screen_filter():
    p = place("screen_filter")
    shop, api = repo(p / "Shop"), repo(p / "api")
    w = worktree(shop, "login", "-b", "feat/Form")
    worktree(shop, "cart"), worktree(api, "login"), worktree(api, "日本", "-b", "japan")
    # Only the list: below it stand the details of the selected one, as soon as they are read.
    names = lambda t: [l.split()[0] for l in re.findall(r"│[ ▌](\S.*)", t.text().split("├")[0]) if not l.startswith("/")]
    with Prompt(p) as t:
        t.until(lambda: t.selected() and "reading" not in t.text())
        t.until(lambda: len(names(t)) == 4)
        # Letters that are commands elsewhere are only letters here.
        for text, want in {"FORM": ["login"], "x": [], "shop/": ["cart", "login"], "本": ["日本"], "jap": ["日本"]}.items():
            t.press("/", *text), t.until(lambda: names(t) == want)
            t.press(*["\x7f"] * len(text)), t.until(lambda: len(names(t)) == 4)
            t.press(ESCAPE), t.read(0.1)
        t.press("/", "login"), t.until(lambda: names(t) == ["login", "login"])
        assert not t.screen.cursor.hidden, "the cursor is where one types"
        t.press(ESCAPE), t.until(lambda: t.screen.cursor.hidden)
        same(names(t), ["login", "login"], "one Escape ends the typing and keeps the filter")
        t.press("j"), t.until(lambda: "feat/Form" not in t.selected() and "login" in t.selected())
        t.press(ESCAPE), t.until(lambda: len(names(t)) == 4 and "login" in t.selected() and "feat/Form" not in t.selected())
        t.press("/", "form", ENTER)
        same(t.left(), (0, f"{w}\n"))


@check("live", "Enter prints the exact path, whatever its name, and stays when the worktree has gone meanwhile")
def screen_enter():
    p = place("screen_enter")
    r = repo(p / "r")
    odd = worktree(r, "odd", at=p / "with  two\tspaces é日本")
    gone, _ = worktree(r, "gone"), worktree(r, "other")
    with Prompt(p) as t:
        t.until(lambda: t.line("gone") and t.line("other") and t.line("two"))
        t.select("gone")
        git(r, "worktree", "remove", "--force", gone)
        t.press(ENTER)
        t.until(lambda: t.line("gone is gone"))
        t.until(lambda: "gone" not in t.selected())
        t.press("/", "日本", ENTER)
        code, out = t.left()
        same((code, out), (0, f"{odd}\n"))
        assert os.path.samefile(out[:-1], odd)


# Panels


@check("rule", "? opens a panel over the list, and Escape and q close that and not the screen")
def screen_keys():
    p = place("screen_keys")
    worktree(repo(p / "r"), "w")
    with Terminal(p) as t:
        t.until(lambda: "w" in t.selected())
        for key in (ESCAPE, "q"):
            t.press("?"), t.until("filters by")
            t.press(key), t.gone("filters by")
        t.press("?"), t.until("filters by")
        t.press("\x03")
        same(t.end(), 130)


# One for each intent of the page, done from the screen


@check("live", "d shows the commits, the files and the text that git says a worktree has changed, without entering it")
def screen_diff():
    p = place("screen_diff")
    r = repo(p / "r")
    w = worktree(r, "w", "-b", "feat")
    commit(w, "-- odd", "-- a line\n", "first"), commit(w, "a.txt", lib.LINES.replace("line 5\n", "line five\n"), "second")
    git(w, "rm", "-q", "b.txt"), write(w / "-- odd", "-- another\n"), write(w / "loose/日本", "1\n2\n")
    write(w / "long", "".join(f"row {i}\n" for i in range(100)))
    with Terminal(p, size=(100, 60)) as t:
        t.until(lambda: "w" in t.selected())
        t.press("d")
        for l in git(r, "log", "--format=%h %s", "main..feat").split("\n"):
            t.until(lambda: t.line(*l.split(" ", 1)))
        t.until(lambda: "row 5" in t.text())  # the panel is open all the way
        for l in git(w, "diff", "--numstat", "main").split("\n"):
            added, deleted, name = l.split("\t")
            assert t.line(added != "0" and f"+{added}" or "", f"-{deleted}", name), l
        assert t.line("?", "+2", "loose/日本") and t.line("?", "+100", "long")
        assert t.line("-line 5") and t.line("+line five") and t.line("+-- another"), t.text()
        assert not t.line("row 99")
        t.press(*"    "), t.until(lambda: t.line("row 99"))
        t.press(*["\x1b[5~"] * 4), t.until(lambda: t.line("second"))
        t.press("q"), t.gone("second")
        assert "w" in t.selected(), "q closes the panel and not the screen"
        git(r, "branch", "-m", "main", "trunk")
        t.press("d")
        t.until(lambda: t.line("not known which branch is main"))
        t.press(ESCAPE), t.gone("not known")
        t.press("q")
        same(t.end(), 0)


@check("live", "x asks first, any key but y keeps the worktree, and a refusal names each thing that would be lost")
def screen_remove():
    p = place("screen_remove")
    r = repo(p / "r")
    w, fresh = worktree(r, "w", "-b", "feat"), worktree(r, "fresh")
    tip = commit(w, "own")
    write(w / "a.txt", "edited\n"), write(w / ".env"), write(w / "loose one"), write(w / "loose two")
    git(r, "worktree", "lock", "--reason", "mine", w)
    before = whole(r, w)
    with Terminal(p) as t:
        t.until(lambda: t.line("fresh", "new") and t.line("feat", "open"))
        t.press("x")
        t.until(lambda: "remove fresh" in t.text() and "trash" in t.text())
        t.press("n"), t.gone("remove fresh")
        t.press("x"), t.until("remove fresh")
        t.press(ENTER), t.gone("remove fresh")
        assert fresh.exists() and trash(p) == []

        t.select("w")
        t.press("x"), t.until("remove w")
        # What is known to be in the way is there before one answers.
        t.until(lambda: all(t.line(k) for k in ("changed", "untracked", "ignored", "commits", "locked")))
        t.press("y"), t.until("stays where it is")
        for kind, name in {"changed": "a.txt", "ignored": ".env", "locked": "mine", "commits": tip[:7], "untracked": "loose one"}.items():
            t.until(lambda: t.line(kind, name))
        assert t.line("loose two")
        same(whole(r, w), before)
        same(trash(p), [])
        t.press("q"), t.gone("stays where it is")

        t.select("fresh")
        t.press("x"), t.until("remove fresh"), t.press("y")
        t.until(lambda: not fresh.exists() and "fresh" not in t.selected() and t.line("trash", "fresh"))
        t.until(lambda: "w" in t.selected() and "1 worktree " in t.text())
        assert not has_branch(r, "fresh")
        same([x["path"] for x in trash(p)], [str(fresh)])


@check("live", "whoever leaves while a removal runs gets a whole one, and Ctrl-C leaves nothing half done that cannot be ended")
def screen_leaves_busy():
    p = place("screen_leaves_busy")
    r = repo(p / "r")
    executable(p / "bin/lsof", '#!/bin/sh\nsleep 1\nexec /usr/sbin/lsof "$@"\n')
    for key, code in {"q": 0, "\x03": 130}.items():
        w = worktree(r, "w")
        with Prompt(p, env={"PATH": f"{p}/bin:{lib.ENV['PATH']}"}) as t:
            t.until(lambda: "new" in t.selected())
            t.press("x"), t.until("remove w"), t.press("y")
            t.until("removing w")
            t.press(key)
            same(t.left(), (code, ""))
        if key == "q":
            assert not w.exists(), "it left before the removal was done"
        else:
            assert w.exists() and has_branch(r, "w")
            same(subprocess.run(["/usr/bin/pgrep", "-f", f"json remove {w}"], capture_output=True).stdout, b"", "nothing runs on")


@check("live", "t lists what git holds in the trash, Enter and y bring the chosen one back, and what is in the way is said")
def screen_trash():
    p = place("screen_trash")
    r = repo(p / "r")
    ws = {n: worktree(r, n, "-b", f"feat/{n}") for n in ("one", "two")}
    with Terminal(p) as t:
        t.until(lambda: t.line("one") and t.line("two"))
        t.press("t"), t.until("the trash is empty")
        t.press(ESCAPE), t.gone("the trash is empty")
        for w in ws.values():
            lib.answer(p, "remove", w)
        t.press("t")
        t.until(lambda: t.line("one", "feat/one", "now", "worktrees/one") and t.line("two", "feat/two", "now", "worktrees/two"))
        size = subprocess.check_output(["/usr/bin/du", "-sk", r / ".git/worktree-trash" / trash(p)[0]["id"]]).split()[0].decode()
        assert t.line("worktrees/one", f"{size}K"), t.text()
        two = lambda: next(l for l in t.screen.display if "worktrees/two" in l)
        BAR in two() or t.press("j")
        t.until(lambda: BAR in two())
        write(ws["two"] / "mine")
        t.press(ENTER), t.until("restore two"), t.press("y")
        t.until("is not restored")
        assert (ws["two"] / "mine").exists() and len(trash(p)) == 2
        (ws["two"] / "mine").unlink(), ws["two"].rmdir()
        t.press(ESCAPE), t.gone("is not restored")

        t.press("t"), t.until(lambda: t.line("worktrees/two"))
        BAR in two() or t.press("j")
        t.until(lambda: BAR in two())
        t.press(ENTER), t.until("restore two"), t.press("n"), t.gone("restore two")
        assert not ws["two"].exists()
        t.press("t"), t.until(lambda: t.line("worktrees/two"))
        BAR in two() or t.press("j")
        t.until(lambda: BAR in two())
        t.press(ENTER), t.until("restore two"), t.press("y")
        t.until(lambda: "feat/two" in t.selected() and "new" in t.selected())
        same(git(ws["two"], "status", "--porcelain", "--branch"), "## feat/two")
        same([x["path"] for x in trash(p)], [str(ws["one"])])


@check("live", "n types a name, says what it will do, and makes the worktree from what somebody else has just pushed")
def screen_new():
    p = cloned("screen_new")
    r = p / "r"
    worktree(r, "old")
    tip = push(p, {"theirs": "x\n"})
    path = r / ".github/worktrees/feat/form"
    with Terminal(p) as t:
        t.until(lambda: t.line("old", "new"))
        # q and y are letters here.
        t.press("n"), t.until("new worktree")
        t.press("q", "y", "\x7f", "\x7f", *"feat/form")
        t.until(lambda: t.line("feat/form") and not t.screen.cursor.hidden)
        t.press(ENTER), t.until(lambda: t.line("y", "makes it"))
        assert not path.exists() and git(r, "rev-parse", "main") != tip
        t.press("y"), t.until(lambda: "feat/form" in t.selected() and "new" in t.selected())
        same((git(path, "rev-parse", "HEAD"), git(path, "branch", "--show-current")), (tip, "feat/form"))
        same(git(r, "rev-parse", "main"), tip, "main is up to date")
        same(git(r, "status", "--porcelain"), "")

        before = git(r, "for-each-ref"), git(r, "worktree", "list")
        for name, why in {"old": "old", "a..b": "cannot be a branch name", "--help": "cannot be a branch name"}.items():
            t.press("n"), t.until("new worktree"), t.press(*name, ENTER), t.until(lambda: t.line("y", "makes it")), t.press("y")
            t.until("not done"), t.until(why)
            t.press(ESCAPE), t.gone("not done")
        t.press("n"), t.until("new worktree"), t.press("x", ESCAPE), t.gone("new worktree")
        same((git(r, "for-each-ref"), git(r, "worktree", "list")), before)

        (p / "origin.git").rename(p / "away")
        t.press("n"), t.until("new worktree"), t.press(*"far", ENTER), t.until(lambda: t.line("y", "makes it")), t.press("y")
        t.until("last known main")
        t.press(ESCAPE), t.until(lambda: "far" in t.selected())
        t.press("q")
        same(t.end(), 0)


@check("live", "with no worktree at all the screen says so, and n makes the first one in the repository of the current folder")
def screen_empty():
    p = place("screen_empty")
    r = repo(p / "r")
    with Terminal(p, cwd=r) as t:
        t.until("no worktrees")
        t.press("j", "k", "x", "d", ENTER), t.read(0.2)
        assert t.p.poll() is None and "no worktrees" in t.text()
        t.press("n"), t.until("new worktree"), t.press(*"first", ENTER), t.until(lambda: t.line("y", "makes it")), t.press("y")
        t.until(lambda: "first" in t.selected())
        assert (r / ".github/worktrees/first/.git").is_file()


@check("live", "c lists what is finished and what of it stays, and y removes just those, in every repository")
def screen_clean():
    p = place("screen_clean")
    a, b = repo(p / "a"), repo(p / "b")
    done, dirty, unfinished = squashed(a, "done", "done"), squashed(a, "dirty", "dirty-branch"), worktree(a, "unfinished")
    commit(unfinished, "x"), write(dirty / "loose")
    merged = worktree(b, "merged")
    commit(merged, "m"), git(b, "merge", "-q", "--no-ff", "--no-edit", "merged")
    with Terminal(p) as t:
        t.until(lambda: t.line("done", "squashed") and t.line("merged", "merged"))
        t.press("c"), t.until("nothing can go")
        # A commit of the last day may be that of an agent between two steps.
        t.until(lambda: t.line("done", "recent") and t.line("merged", "recent") and t.line("dirty", "recent"))
        t.press("y", ESCAPE), t.gone("nothing can go")
        same(trash(p), [])
        for w in (done, dirty, merged):
            log = Path(git(w, "rev-parse", "--absolute-git-dir")) / "logs/HEAD"
            log.write_text(re.sub(r"> \d+ ", f"> {int(time.time()) - 200_000} ", log.read_text()))
        t.press("c"), t.until("clean up 2 worktrees")
        t.until(lambda: t.line("done", "goes") and t.line("merged", "goes") and t.line("dirty", "1 untracked"))
        assert not t.line("unfinished", "goes")
        t.press(ESCAPE), t.gone("clean up")
        same(trash(p), [])
        t.press("c"), t.until("clean up 2 worktrees"), t.press("y")
        t.until(lambda: not done.exists() and not merged.exists() and t.line("2 worktrees", "in the trash"))
        assert dirty.exists() and unfinished.exists()
        same({x["path"] for x in trash(p)}, {str(done), str(merged)})
        t.until(lambda: "2 worktrees  1 finished" in t.text())


@check("live", "l merges into main what git merge --no-ff would, takes the worktree away, and stops at a conflict with nothing changed")
def screen_land():
    p = place("screen_land")
    r = repo(p / "r")
    w, odd = worktree(r, "w", "-b", "feat/w"), worktree(r, "odd")
    commit(w, "one"), commit(w, "two"), commit(odd, "a.txt", "odd\n"), worktree(r, "fresh")
    write(w / "loose")
    when = {"GIT_AUTHOR_DATE": "1700000000 +0000", "GIT_COMMITTER_DATE": "1700000000 +0000"}
    executable(r / ".git/hooks/commit-msg", "#!/bin/sh\n")
    twin = p.parent / f"{p.name}-twin"
    git(p, "clone", "-q", r, twin), git(twin, "merge", "-q", "--no-ff", "-m", "Merge branch 'feat/w'", "origin/feat/w", env=when)
    want = git(twin, "rev-parse", "HEAD")
    with Terminal(p, env=when) as t:
        t.select("w")
        main = git(r, "rev-parse", "main")
        t.press("l"), t.until("land w"), t.until(lambda: t.line("untracked", "loose"))
        assert not t.line("│   │", git(w, "rev-parse", "HEAD")[:7]), "commits that only it has are what lands"
        t.press("y"), t.until("stays where it is"), t.until(lambda: t.line("untracked", "loose"))
        same(git(r, "rev-parse", "main"), main)
        t.press(ESCAPE), t.gone("stays where it is")
        (w / "loose").unlink()
        t.press("l"), t.until("land w"), t.press("n"), t.gone("land w")
        t.press("l"), t.until("land w"), t.press("y")
        t.until(lambda: t.line("w has landed") and t.line("commit-msg hook"))
        same(git(r, "rev-parse", "main"), want)
        assert not w.exists() and not has_branch(r, "feat/w") and (r / "two").exists()
        same([x["path"] for x in trash(p)], [str(w)])
        t.press(ESCAPE), t.gone("commit-msg")

        commit(r, "a.txt", "main\n")
        main = git(r, "rev-parse", "main")
        for name, why in {"odd": "conflicts with main in a.txt", "fresh": "no commit of its own"}.items():
            t.select(name)
            t.press("l"), t.until(f"land {name}"), t.press("y")
            t.until("not done"), t.until(lambda: why in " ".join(re.sub("[│╭╮╰╯─]", " ", t.text()).split()))
            t.press(ESCAPE), t.gone("not done")
            t.until(lambda: "reading" not in t.text())
        same(git(r, "rev-parse", "main"), main)
        assert odd.exists() and has_branch(r, "odd")


@check("live", "u brings main up to date in every repository, and tells where it cannot and why")
def screen_update():
    p = cloned("screen_update")
    r, _lone = p / "r", repo(p / "lone")
    worktree(r, "w")
    tip = push(p, {"theirs": "x\n"})
    git(p, "clone", "-q", p / "origin.git", p / "split")
    git(p / "split", "reset", "-q", "--hard", "HEAD~"), commit(p / "split", "own")
    stuck = git(p / "split", "rev-parse", "main")
    with Terminal(p) as t:
        t.until(lambda: t.line("w", "new"))
        t.press("u"), t.until("update main"), t.press("n"), t.gone("update main")
        assert git(r, "rev-parse", "main") != tip
        t.press("u"), t.until("update main"), t.press("y")
        t.until(lambda: t.line("/r", "updated", "1 commit"))
        t.until(lambda: t.line("/split", "diverged") and t.line("/lone", "no-remote"))
        same((git(r, "rev-parse", "main"), git(p / "split", "rev-parse", "main")), (tip, stuck))
        same(git(r, "status", "--porcelain"), "")
        t.press(ESCAPE), t.gone("diverged")
        t.until(lambda: t.line("w", "new", "-1"))


@check("rule", "? names every key of ADR-002")
def screen_keys_all():
    p = place("screen_keys_all")
    with Terminal(p) as t:
        t.press("?"), t.until(lambda: t.line("│ q"))
        rows = [l.strip(" │").split() for l in t.screen.display if l.count("│") == 4]
        same({r[0] for r in rows if r} >= {"j", "enter", "/", "d", "n", "x", "c", "l", "u", "t", "?", "esc", "q"}, True, t.text())


@check("live", "the programs of the screen itself are never what is in the way, also while it still reads")
def screen_own_programs():
    p = place("screen_own_programs")
    w = worktree(repo(p / "r"), "w")
    # A du that takes long, and stands in the worktree meanwhile.
    executable(p / "bin/du", '#!/bin/sh\ncd "$3" && exec /bin/sleep 20\n')
    with Terminal(p, env={"PATH": f"{p}/bin:{lib.ENV['PATH']}"}) as t:
        t.until(lambda: "new" in t.selected() and "sizes" in t.text())
        there = lambda: subprocess.run(["/usr/sbin/lsof", "-a", "-d", "cwd", "-c", "sleep", "-Fn"], capture_output=True).stdout
        t.until(lambda: str(w).encode() in there())
        t.press("x"), t.until("remove w"), t.press("y")
        t.until(lambda: not w.exists(), 15)
        t.press("q")
        same(t.end(), 0)
        assert b"/trash" not in there() and b"screen_own_programs" not in there(), "nothing of it runs on"


@check("live", "the list says what git and du say: branch, age, commits ahead and behind, changes, finished or not, and the size")
def screen_facts():
    p = place("screen_facts")
    r = repo(p / "r")
    squashed(r, "squashed", "squashed")
    ahead = worktree(r, "ahead", "-b", "feat/ahead")
    commit(ahead, "x"), commit(ahead, "y")
    write(ahead / "big", "z" * 3_000_000), write(ahead / "a.txt", "changed\n")
    commit(r, "later")
    merged = worktree(r, "merged")
    commit(merged, "m"), git(r, "merge", "-q", "--no-ff", "-m", "merge", "merged")
    fresh = worktree(r, "fresh")
    subprocess.run(["git", "-C", str(fresh), "checkout", "-q", "--detach"], check=True)
    with Terminal(p, size=(130, 24)) as t:
        settled(t)
        for tree in (ahead, merged, fresh, r / ".github/worktrees/squashed"):
            line = next(l for l in t.text().split("\n") if re.match(f"│[▌ ]{tree.name} ", l))
            behind, front = git(r, "rev-list", "--left-right", "--count", f"main...{git(tree, 'rev-parse', 'HEAD')}").split()
            branch = git(tree, "branch", "--show-current") or "detached"
            du = int(subprocess.run(["/usr/bin/du", "-sk", str(tree)], capture_output=True, text=True, check=True).stdout.split()[0])
            size = f"{du / 1024:.1f}M" if du >= 1000 else f"{du}K"
            for fact in (branch, f"+{front}", f"-{behind}", size):
                assert fact in line, (fact, line)
        words = [re.sub("[│▌]", " ", l).split()[:3] for l in t.text().split("\n")]
        assert ["merged"] * 3 in words and ["squashed"] * 3 in words, words
        changed = [l for l in git(ahead, "status", "--porcelain").split("\n") if l[:2].strip() == "M"]
        untracked = [l for l in git(ahead, "status", "--porcelain").split("\n") if l[:2] == "??"]
        line = t.line("feat/ahead")
        assert " open " in line and f"{len(changed)} changed" in line and f"{len(untracked)} untracked" in line, line


# What is drawn


@check("rule", "the last line names the keys that make sense right now, as many as fit, and what goes on")
def screen_foot():
    p = place("screen_foot")
    r = repo(p / "r")
    foot = lambda t: t.screen.display[-1]
    with Terminal(p, cwd=r, size=(130, 12)) as t:
        t.until(lambda: "n new" in foot(t))
        assert not re.search("enter|diff|remove|land|filter", foot(t)), "there is nothing to do that with"
        commit(worktree(r, "open"), "x"), worktree(r, "fresh")
        t.press("n"), t.until("new worktree"), t.press("a", ENTER), t.until(lambda: t.line("y", "makes it")), t.press("y")
        t.until("a is made"), t.press("k")  # what was done stands there until the next key
        t.until(lambda: all(k in foot(t) for k in ("enter", "d diff", "x remove", "/ filter", "? keys")))
        t.select("open"), t.until(lambda: "l land" in foot(t))
        t.select("fresh"), t.until(lambda: "l land" not in foot(t)), "without a commit there is nothing to land"
        assert "c clean" not in foot(t)
        git(r, "merge", "-q", "--no-ff", "--no-edit", "open")
        t.press("u"), t.until("update main"), t.press("y"), t.until("main moved"), t.press(ESCAPE)
        t.until(lambda: "c clean" in foot(t))
        t.press("/"), t.until(lambda: "esc" in foot(t) and "diff" not in foot(t))
        t.press(ESCAPE)
        for columns in (100, 80, 60, 40):
            t.resize(columns, 12)
            t.until(lambda: len(foot(t)) == columns and "? keys" in foot(t) and foot(t).endswith("╯"))


@check("live", "below the list stands the whole path of the selected one, with the names of what is in the way")
def screen_detail():
    p = place("screen_detail")
    r = repo(p / "r")
    w = worktree(r, "w")
    write(w / "loose one"), commit(w, "x"), write(w / "a.txt", "edit\n")
    with Terminal(p, size=(200, 24)) as t:
        t.until(lambda: t.line("untracked loose one") and t.line("changed a.txt"))
        assert t.line(f"│ {w} ") and t.line("commits " + git(w, "rev-parse", "HEAD")[:7])
        t.resize(200, 10)
        t.until(lambda: not t.line("loose one") and t.line("w", "open"))


NEON, DEEP = "b82cff", "370d4d"  # (184, 44, 255) and (55, 13, 77), the two of phactory that its shader lights
rgb = lambda c: tuple(int(c[i : i + 2], 16) for i in (0, 2, 4))


def scene(name):
    """A finished, an open and blocked, and a new worktree, and one with a program that ph calls a working agent."""
    p = place(name)
    r = repo(p / "shop")
    squashed(r, "done", "done")
    commit(worktree(r, "open"), "x"), worktree(r, "fresh"), worktree(r, "agent")
    executable(p / "bin/ph", f"#!/bin/sh\ncat '{p}/panes.json'\n")
    write(p / "panes.json", '[{"pane": "p1", "folder": "%s", "state": "working"}]' % (r / ".github/worktrees/agent"))
    return p, r, {"PATH": f"{p}/bin:{lib.ENV['PATH']}", "PH_SOCK": "/nowhere"}


def settled(t):
    t.until(lambda: "reading" not in t.text() and t.selected())
    quiet = time.time() + 0.4
    while time.time() < quiet:
        t.read(0.05)


@check("published", "in a ph pane the frame, the title, the names and the selected row have exactly phactory's two neon colours")
def screen_look_ph():
    p, r, env = scene("screen_look_ph")
    with Terminal(p, env={**env, "PH_PANE": "x"}) as t:
        settled(t)
        lines = t.look()
        same({c for l in lines for x, c, _ in l if x in "╭╮╰╯├┤│▌"}, {NEON})
        same({g for l in lines for _, _, g in l} - {"default"}, {DEEP})
        row = next(l for l in lines if l[1][0] == BAR)
        same({g for _, _, g in row[1:-1]}, {DEEP}, "the whole row stands on its ground")
        near = lambda c: any(0 < max(abs(a - b) for a, b in zip(rgb(c), rgb(n))) <= 10 for n in (NEON, DEEP))
        t.press("x"), t.until("remove"), settled(t)
        for l in lines + t.look():
            same([c for cell in l for c in cell[1:] if c != "default" and near(c)], [])
        panel = [c for l in t.look() for x, c, _ in l if x in "╭╮╰╯│"]
        assert panel.count(NEON) > 8 and panel.count(NEON) < len(panel), "the panel glows and what is behind it does not"


@check("published", "outside of ph the same things turn through purple, blue and hot pink by their place")
def screen_look_outside():
    from look import near, turn

    p, r, env = scene("screen_look_outside")
    with Terminal(p, env=env) as t:
        settled(t)
        for y, l in enumerate(t.look()):
            for x, (letter, colour, ground) in enumerate(l):
                if letter in "╭╮╰╯├┤│":
                    assert near(rgb(colour), turn(x, y), 1), (x, y, colour)
                assert ground == "default" or near(rgb(ground), (50, 34, 77), 1), ground


@check("published", "green is only for finished, amber only for a blocker, and a working agent has its mark, which turns")
def screen_look_meaning():
    p, r, env = scene("screen_look_meaning")
    program = sleeper(r / ".github/worktrees/agent")
    try:
        for more in ({}, {"PH_PANE": "x"}):
            with Terminal(p, env={**env, **more}, size=(130, 14)) as t:
                settled(t)
                words = lambda colour: " ".join("".join(x for x, c, _ in l if c == colour) for l in t.look()).split()
                same(words("29c979"), ["squashed"])
                amber = " ".join(words("fbb729"))
                assert "1commitonlyhere" in amber.replace(" ", "") and "sleep" in amber, amber
                same(words("ff5c5c"), [])
                marks = set()
                t.until(lambda: marks.update(words("4fa3ff")) or len(marks) == 4)
                same(marks, set("◐◓◑◒"), "it turns while it works")
    finally:
        program.kill(), program.wait()


@check("rule", "with NO_COLOR there is no colour and nothing moves, and the screen works all the same")
def screen_look_plain():
    p, r, env = scene("screen_look_plain")
    with Terminal(p, env={**env, "NO_COLOR": "1", "PH_PANE": "x"}) as t:
        settled(t)
        t.film = []
        t.select("open")
        t.press("d"), t.until(lambda: t.line("add x"))
        assert len(t.film) <= 8, f"{len(t.film)} frames for five things that changed"
        t.press(ESCAPE), t.gone("add x"), t.press("x"), t.until("remove open"), t.press("n"), t.gone("remove open")
        t.press("q")
        same(t.end(), 0)
        same(re.findall(rb"\x1b\[[0-9;]*m", t.raw), [], "not one escape for a colour")


# Motion, and odd terminals


def place_of(look, ground):
    """Where the ground of the selected row is, between two rows too: the middle of all its cells in the list."""
    rows = [(y, sum(g == ground for _, _, g in l[1:-1])) for y, l in enumerate(look[1:-1])]
    all = sum(n for _, n in rows)
    return sum(y * n for y, n in rows) / all if all else None


@check("published", "the selection, a panel and a number go to their place in 200 ms, fast and then settling, and no key waits for them")
def screen_motion():
    p, r, env = scene("screen_motion")
    worktree(r, "last")
    with Prompt(p, env={**env, "PH_PANE": "x"}, size=(100, 15)) as t:
        t.film = []
        settled(t)
        counts = [int(m[1]) for f in t.film if (m := re.search(r"(\d+) worktrees", "".join(c[0] for c in f[0])))]
        same((counts[0] < 5, counts[-1], counts == sorted(counts), len(set(counts)) > 2), (True, 5, True, True), counts)

        for keys, sign in (("jjjj", 1), ("kkkk", -1), ("j", 1)):  # one row too is a way
            a, t.film, start = place_of(t.look(), DEEP), [], time.time()
            t.press(keys)
            t.until(lambda: t.film and abs(place_of(t.film[-1], DEEP) - a) == len(keys))
            took = time.time() - start
            way = [(place_of(f, DEEP) - a) * sign for f in t.film]
            same(way, sorted(way), "it never goes back")
            between = [w for w in way if 0 < w < len(keys)]
            # 200 ms along 1 - (1 - t)^4, but a row has only 98 cells to turn: the last of them turns before the time is up.
            last = 0.2 * (1 - (1 / (98 * len(keys))) ** 0.25)
            assert len(between) >= 3 and took > last, (way, took, last)
            # The curve is over half of the way after 0.16 of the time.
            assert sorted(way)[len(way) // 2] > len(keys) / 2, way

        t.film = []
        t.press("?"), t.until(lambda: t.line("│ q")), settled(t)
        wide = lambda f: max(sum(c[1] == NEON for c in l) for l in f)
        widths = [wide(f) for f in t.film]
        assert len({w for w in widths if widths[0] < w < widths[-1]}) >= 2, widths
        t.press(ESCAPE), settled(t)

        # The state changes at once: Enter right behind the keys goes to where they lead.
        t.press("kkkkkjjj" + ENTER)
        code, out = t.left()
        assert code == 0 and out.endswith("/last\n"), out


@check("rule", "nothing is sent while nothing moves")
def screen_silence():
    p, r, env = scene("screen_silence")
    with Terminal(p, env=env) as t:
        settled(t)
        for key in ("", "j", "?"):
            key and t.press(key)
            settled(t)
            assert t.read(1.5) == b"", f"after {key!r}: {t.raw[-300:]}"


ODD = ["a" * 200, "日本語の長い名前" * 6, f"e{chr(0x301)} accent", "two\nlines", "red\x1b[31m", "emoji \U0001f333\U0001f332"]


@check("rule", "long, wide and hostile names keep the frame straight at any size, also when the size changes under a panel")
def screen_sizes():
    p = place("screen_sizes")
    r = repo(p / "r")
    for i, n in enumerate(ODD):
        worktree(r, n, "-b", f"b{i}", at=p / n)
    worktree(r, "x" * 150, at=p / "x")

    def straight(columns, lines):
        rows = t.look()
        ends = {(l[0][0], l[-1][0]) for l in rows}
        return len(rows) == lines and ends <= {("╭", "╮"), ("│", "│"), ("│", "┃"), ("├", "┤"), ("╰", "╯")} and rows[-1][0][0] == "╰"

    with Terminal(p, size=(40, 10)) as t:
        t.until(lambda: "phorest" in t.text() and "reading" not in t.text())
        for columns, lines in ((40, 10), (200, 50), (80, 24), (23, 6), (120, 35), (40, 10)):
            t.resize(columns, lines)
            t.until(lambda: straight(columns, lines))
            for _ in ODD:
                t.press("j"), settled(t)
                assert BAR in t.text() and straight(columns, lines), t.text()
            t.press(*"k" * len(ODD))
            for key in "?dx":
                t.press(key), t.read(0.5), settled(t)
                assert straight(columns, lines), t.text()
                t.resize(columns + 7, lines + 3), t.until(lambda: straight(columns + 7, lines + 3))
                t.resize(columns, lines), t.until(lambda: straight(columns, lines))
                t.press(ESCAPE), settled(t)
        for columns, lines in ((12, 3), (7, 2), (1, 1), (3, 40), (200, 1), (60, 20)):
            t.resize(columns, lines)
            t.press("j", "?", "j", ESCAPE, "x", "n", "/", "a", ESCAPE, ESCAPE), t.read(0.2)
            assert t.p.poll() is None, f"{columns}x{lines}"
        t.until(lambda: straight(60, 20))
        t.press("q")
        same(t.end(), 0)


@check("rule", "hundreds of worktrees scroll under the selection, and the line at the right says where one is")
def screen_hundreds():
    p = place("screen_hundreds")
    r = repo(p / "r")
    first = worktree(r, "n000")
    admin = r / ".git/worktrees/n000"
    # git makes the first one, the others are copies of it, which costs no process.
    for i in range(1, 250):
        n = f"n{i:03}"
        shutil.copytree(first, first.parent / n), shutil.copytree(admin, admin.parent / n)
        shutil.copy(r / ".git/refs/heads/n000", r / ".git/refs/heads" / n)
        for f in (first.parent / n / ".git", admin.parent / n / "gitdir", admin.parent / n / "HEAD"):
            f.write_text(f.read_text().replace("n000", n))
    same(len(git(r, "worktree", "list").split("\n")), 251, "the fixture")
    with Prompt(p, size=(100, 20)) as t:
        t.until(lambda: "250 worktrees" in t.text())
        thumb = lambda: [y for y, l in enumerate(t.look()) if l[-1][0] == "┃"]
        assert thumb()[0] == 1
        t.press("j" * 300), t.until(lambda: "n249" in t.selected() and thumb()[-1] == 15)
        t.press("k" * 125), t.until(lambda: "n124" in t.selected() and 5 < thumb()[0] < 11)
        t.press("/", "24"), t.until(lambda: "13 of 250 worktrees" in t.text()), t.press("9")
        t.until(lambda: "n249" in t.selected())
        t.press(ENTER)
        same(t.left(), (0, f"{first.parent}/n249\n"))
