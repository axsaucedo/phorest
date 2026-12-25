"""Phase 4: the screen. A person sits at a real pseudo terminal, and pyte says what is on it.

git and the files say what happened. ADR-002, "The screen" and "The look", says what is drawn.
"""

import fcntl
import os
import pty
import re
import select
import signal
import struct
import subprocess
import termios
import time

import pyte

import lib
from effects import back, has_branch, trash, whole
from lib import check, commit, git, place, repo, same, worktree, write

DOWN, ENTER, ESCAPE = "\x1b[B", "\r", "\x1b"
BAR = "▌"
FRAME_END = b"\x1b[?2026l"


class Terminal:
    """A terminal with a program in it. `pipe` sends what the program prints into a pipe, as the zsh function does."""

    def __init__(self, p, *cmd, size=(100, 30), pipe=False, cwd=None, env=None):
        self.screen = pyte.Screen(*size)
        self.stream = pyte.ByteStream(self.screen)
        self.raw, self.rest, self.frames, self.film = b"", b"", 0, None
        self.main, self.side = pty.openpty()
        self.resize(*size, first=True)
        self.before = termios.tcgetattr(self.side)

        def own():
            os.setsid()
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        env = {**lib.ENV, "WTT_ROOT": str(p), "TERM": "xterm-256color", **(env or {})}
        out = subprocess.PIPE if pipe else self.side
        self.p = subprocess.Popen(cmd or [lib.WTT], cwd=cwd or p, env=env, stdin=self.side, stdout=out, stderr=self.side, preexec_fn=own)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.p.poll() is None and self.p.kill()
        self.p.wait()
        self.p.stdout and self.p.stdout.close()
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
        """Moves down until this one is selected."""
        self.until(self.selected)
        for _ in range(50):
            if self.selected().split()[0] == name:
                return
            was = self.selected()
            self.press("j")
            self.until(lambda: self.selected() not in ("", was))
        raise AssertionError(f"{name} cannot be reached\n{self.text()}")

    def end(self):
        """Waits for the program to leave. The exit code and what it printed into the pipe."""
        end = time.time() + 60
        while self.p.poll() is None:
            assert time.time() < end, f"it does not leave\n{self.text()}"
            self.read(0.05)
        while self.read(0.05):
            pass
        return self.p.returncode, self.p.stdout.read().decode() if self.p.stdout else None

    def given_back(self):
        """The terminal is as it was before."""
        same(termios.tcgetattr(self.side), self.before, "the settings of the terminal")
        last = lambda mode: re.findall(rb"\x1b\[\?%d([hl])" % mode, self.raw)[-1:]
        same((last(1049), last(25)), ([b"l"], [b"h"]), "the other screen is left, the cursor is back")


def squashed(r, name, branch):
    """A worktree whose two commits reached main as one."""
    w = worktree(r, name, "-b", branch)
    commit(w, "form.txt", "one\ntwo\n", "a form to log in"), commit(w, "a.txt", "changed\n", "use the form")
    git(r, "merge", "-q", "--squash", branch), git(r, "commit", "-qm", f"{branch} as one")
    return w


def sleeper(w):
    return subprocess.Popen(["/bin/sleep", "300"], cwd=w)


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
        with Terminal(p, pipe=True) as t:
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
            t.press("y")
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
            same(t.end(), (0, ""))
            t.given_back()
    finally:
        program.kill(), program.wait()


@check("live", "the zsh function goes to the worktree that is chosen on the screen, and stays where it is when none is")
def screen_shell():
    p = place("screen_shell")
    w = worktree(repo(p / "r"), "with space", "-b", "ws")
    env = {"PATH": f"{lib.WTT.parent}:{lib.ENV['PATH']}"}
    for keys, want in {ENTER: f"[0] {w}", "q": f"[0] {p}", "\x03": f"[130] {p}"}.items():
        script = 'eval "$(command wtt shell)"\nwtt\nprint -r -- "[$?] $PWD"'
        with Terminal(p, "/bin/zsh", "-f", "-c", script, size=(250, 20), env=env) as t:
            t.until("with space")
            t.press(keys)
            t.end()
            after = t.raw.decode().rsplit("\x1b[?1049l", 1)[1]
            lines = re.sub(r"\x1b\[[0-9;?]*[a-z]", "", after).split()
            same(" ".join(lines), want, repr(keys))
