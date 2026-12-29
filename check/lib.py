"""What every check needs: a place, an environment built from nothing, repositories, and a way to run phorest and git.

A check drives the built program from outside and says where its answer comes from:
  live       git, du or lsof, run at that moment
  recorded   real output, kept
  published  a specification
  rule       our own words, mostly ADR-001 and ADR-002
"""

import fcntl
import json
import os
import pty
import re
import shutil
import struct
import subprocess
import termios
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PHOREST = ROOT / "target/release/phorest"
TMP = ROOT / "tmp" / f"check-{os.getpid()}"
SOURCES = ("live", "recorded", "published", "rule")
CHECKS = []

# Nothing is inherited, so no variable of the caller can point at a real repository, and ph is never reached.
ENV = dict(
    PATH="/usr/bin:/bin:/usr/sbin:/sbin",
    HOME=str(TMP / "home"),
    TMPDIR=str(TMP / "tmpdir"),
    GIT_CONFIG_GLOBAL=str(TMP / "home/.gitconfig"),
    GIT_CONFIG_NOSYSTEM="1",
    # The parent too: a ceiling does not count when git starts in that very folder.
    GIT_CEILING_DIRECTORIES=f"{TMP}:{TMP.parent}",
    GIT_AUTHOR_NAME="t",
    GIT_AUTHOR_EMAIL="t@t",
    GIT_COMMITTER_NAME="t",
    GIT_COMMITTER_EMAIL="t@t",
    GIT_EDITOR="true",
    GIT_TERMINAL_PROMPT="0",
    LC_ALL="en_US.UTF-8",
    PHOREST_JOBS="2",
)


def check(source, what):
    """Registers a check. `what` is one sentence that is true when it passes."""
    assert source in SOURCES

    def add(f):
        CHECKS.append((source, what, f))
        return f

    return add


def setup():
    for d in ("home", "tmpdir"):
        (TMP / d).mkdir(parents=True)
    (TMP / "home/.gitconfig").write_text(
        '[init]\n defaultBranch = main\n[gc]\n auto = 0\n[maintenance]\n auto = false\n[protocol "file"]\n allow = always\n[advice]\n detachedHead = false\n'
    )


def cleanup():
    # A check may leave a folder without write permission behind.
    for d, inside, _ in os.walk(TMP):
        for x in inside:
            os.path.islink(f"{d}/{x}") or os.chmod(f"{d}/{x}", 0o700)
    shutil.rmtree(TMP, ignore_errors=True)


def place(name):
    """An empty folder for one check. It is also the PHOREST_ROOT of that check."""
    d = TMP / name
    d.mkdir(parents=True)
    return d


def run(cmd, cwd, env=None, timeout=120):
    cwd = Path(cwd).resolve()
    assert TMP in [cwd, *cwd.parents], f"outside the sandbox: {cwd}"
    return subprocess.run(
        list(map(str, cmd)), cwd=cwd, env={**ENV, **(env or {})}, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout
    )


def git(cwd, *args, ok=True, env=None):
    r = run(["git", *args], cwd, env)
    if ok and r.returncode:
        raise AssertionError(f"git {args} in {cwd}: {r.stderr.decode()}")
    return r.stdout.decode().removesuffix("\n")


def write(path, text="x\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def executable(path, text):
    write(path, text)
    path.chmod(0o755)


def sleeper(d):
    """A program that stands in this folder until it is killed."""
    return subprocess.Popen(["/bin/sleep", "300"], cwd=d)


def commit(d, name, text="x\n", message=None):
    write(d / name, text)
    git(d, "add", "-f", "--", name)
    git(d, "commit", "-qm", message or f"add {name}")
    return git(d, "rev-parse", "HEAD")


LINES = "".join(f"line {i}\n" for i in range(1, 21))


def repo(path, main="main"):
    """A repository with one commit. The first one is made by git, the others are copies of it, which costs no process."""
    template = TMP / f"template-{main}"
    if not template.exists():
        template.mkdir()
        git(template, "init", "-q", "-b", main)
        write(template / ".gitignore", ".env\nlogs/\ntarget\nnode_modules\n.github/worktrees/\n")
        write(template / "b.txt", "base\n")
        git(template, "add", ".")
        commit(template, "a.txt", LINES)
    shutil.copytree(template, path, symlinks=True)
    return path


def worktree(r, name, *args, at=None, start="HEAD"):
    """A linked worktree with a new branch of the same name, in .github/worktrees of its repository."""
    path = at or r / ".github/worktrees" / name
    git(r, "worktree", "add", "-q", *(args or ("-b", name)), path, start)
    return path


def phorest(place, *args, cwd=None, env=None):
    return run([PHOREST, *args], cwd or place, {"PHOREST_ROOT": str(place), **(env or {})})


def on_terminal(place, *args, columns=100, cwd=None, env=None):
    """What phorest writes to a terminal of this width, as bytes. PH_PANE in env makes it a pane of a ph that is not there."""
    main, side = pty.openpty()
    fcntl.ioctl(side, termios.TIOCSWINSZ, struct.pack("HHHH", 50, columns, 0, 0))
    env = {**ENV, "PHOREST_ROOT": str(place), "TERM": "xterm-256color", **(env or {})}
    p = subprocess.Popen([PHOREST, *map(str, args)], cwd=cwd or place, env=env, stdin=subprocess.DEVNULL, stdout=side, stderr=side)
    os.close(side)
    out = b""
    try:
        while part := os.read(main, 65536):
            out += part
    except OSError:  # how a terminal on Linux says that the other side is gone
        pass
    os.close(main)
    p.wait(timeout=60)
    # Where the 1024th byte is a carriage return, the terminal of macOS often sends it twice. It does so for cat as well.
    return re.sub(rb"\r+\n", b"\n", out)


def cells(out):
    """The lines of coloured text as lists of (letter, colour, ground), one for each column. A wide letter takes two."""
    lines, colour, ground = [[]], None, None
    for sgr, letter in re.findall(r"\x1b\[([0-9;]*)m|(.)", out.decode(), re.S):
        if letter == "\n":
            lines.append([])
        elif letter:
            wide = 0 if unicodedata.combining(letter) else 2 if unicodedata.east_asian_width(letter) in "WF" else 1
            lines[-1] += [(letter, colour, ground), ("", colour, ground)][:wide]
        else:
            n = [int(x or 0) for x in sgr.split(";")]
            while n:
                if n[0] == 0:
                    colour = ground = None
                    n = n[1:]
                else:
                    assert n[0] in (38, 48) and n[1] == 2, f"not an exact colour: {sgr}"
                    colour, ground = (tuple(n[2:5]), ground) if n[0] == 38 else (colour, tuple(n[2:5]))
                    n = n[5:]
    return [l for l in lines if l]


def answer(place, *args, code=0, **kw):
    """The one JSON document phorest prints, with the exit code checked."""
    r = phorest(place, *args, "--json", **kw)
    assert r.returncode == code, f"exit {r.returncode}, not {code}: {r.stdout[:500]} {r.stderr.decode()[:500]}"
    return json.loads(r.stdout)


def listed(place, *args, **kw):
    """phorest list as a dictionary by path."""
    ws = answer(place, "list", *args, **kw)["worktrees"]
    got = {w["path"]: w for w in ws}
    assert len(got) == len(ws), "a path is listed twice"
    return got


def same(got, want, what=""):
    assert got == want, f"{what}\n    got  {got!r}\n    want {want!r}"


def kinds(w):
    return {b["kind"]: b["names"] for b in w["blockers"]}
