"""What every check needs: a place, an environment built from nothing, repositories, and a way to run wtt and git.

A check drives the built program from outside and says where its answer comes from:
  live       git, du or lsof, run at that moment
  recorded   real output, kept
  published  a specification
  rule       our own words, mostly ADR-001 and ADR-002
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WTT = ROOT / "target/release/wtt"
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
    WTT_JOBS="2",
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
        '[init]\n defaultBranch = main\n[gc]\n auto = 0\n[protocol "file"]\n allow = always\n[advice]\n detachedHead = false\n'
    )


def cleanup():
    # A check may leave a folder without write permission behind.
    for d, inside, _ in os.walk(TMP):
        for x in inside:
            os.path.islink(f"{d}/{x}") or os.chmod(f"{d}/{x}", 0o700)
    shutil.rmtree(TMP, ignore_errors=True)


def place(name):
    """An empty folder for one check. It is also the WTT_ROOT of that check."""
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
    """A linked worktree with a new branch of the same name, where the owner's rules put it."""
    path = at or r / ".github/worktrees" / name
    git(r, "worktree", "add", "-q", *(args or ("-b", name)), path, start)
    return path


def wtt(place, *args, cwd=None, env=None):
    return run([WTT, *args], cwd or place, {"WTT_ROOT": str(place), **(env or {})})


def answer(place, *args, code=0, **kw):
    """The one JSON document wtt prints, with the exit code checked."""
    r = wtt(place, *args, "--json", **kw)
    assert r.returncode == code, f"exit {r.returncode}, not {code}: {r.stdout[:500]} {r.stderr.decode()[:500]}"
    return json.loads(r.stdout)


def listed(place, *args, **kw):
    """wtt list as a dictionary by path."""
    ws = answer(place, "list", *args, **kw)["worktrees"]
    got = {w["path"]: w for w in ws}
    assert len(got) == len(ws), "a path is listed twice"
    return got


def same(got, want, what=""):
    assert got == want, f"{what}\n    got  {got!r}\n    want {want!r}"


def kinds(w):
    return {b["kind"]: b["names"] for b in w["blockers"]}
