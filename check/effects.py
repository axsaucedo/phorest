"""Phase 2: remove, clean, trash and restore. What ADR-001 says may never be lost, looked for from outside.

Every file is compared by content, mode, link target, time and inode, so a copy would show. git's side is compared as the
files of the worktree's own git folder and as what git says about refs and reflogs.
"""

import json
import os
import random
import re
import shutil
import signal
import stat
import subprocess
import time
from pathlib import Path

import lib
from facts import edit, run_git_fails, snapshot, started
from lib import answer, check, commit, git, kinds, listed, place, repo, same, worktree, write, wtt

DAY = 86400


def full(r, name, branch=None, at=None):
    """A worktree with everything that ADR-001 lists and that fits into one, and all commits that it made."""
    w = worktree(r, name, "-b", branch or name, at=at)
    commits = [commit(w, "a.txt", "first try\n")]  # known to reflogs only, after the amend
    write(w / "a.txt", "second try\n"), git(w, "commit", "-qa", "--amend", "-m", "second try")
    commits.append(git(w, "rev-parse", "HEAD"))
    commits.append(git(w, "commit-tree", "-m", "mine", "-p", "HEAD", "HEAD^{tree}"))
    git(w, "update-ref", "refs/worktree/mine", commits[-1])
    write(w / "b.txt", "stashed\n"), git(w, "stash", "-q")
    for n in ("skip", "assume"):
        commits.append(commit(w, n))
    write(w / "b.txt", "staged\n"), git(w, "add", "b.txt"), write(w / "b.txt", "staged, then edited\n")
    write(w / "index-only", f"only in the index of {name}\n"), git(w, "add", "index-only"), (w / "index-only").unlink()
    git(w, "update-index", "--skip-worktree", "skip"), git(w, "update-index", "--assume-unchanged", "assume")
    write(w / "skip", "hidden edit\n"), write(w / "assume", "hidden edit\n")
    write(w / "untracked"), write(w / "new\nline"), write(w / "ü/日本"), write(w / "-dash")
    write(w / ".env", "SECRET=1\n"), (w / ".env").chmod(0o600)
    write(w / "logs/deep/run"), write(w / "logs/read-only"), (w / "logs/read-only").chmod(0o444)
    write(w / "target/debug/x"), write(w / "sub/node_modules/y")
    (w / "empty").mkdir()
    write(w / "run.sh", "#!/bin/sh\n"), (w / "run.sh").chmod(0o755)
    (w / "link").symlink_to("a.txt"), (w / "dangling").symlink_to("/nowhere/at/all"), (w / "folder-link").symlink_to("logs")
    git(w, "init", "-q", "nest"), commit(w / "nest", "n")
    write(w / "shut/x"), (w / "shut").chmod(0o555)
    for i, f in enumerate(sorted(x for x in w.rglob("*") if ".git" not in x.parts)):
        os.utime(f, ns=(1_600_000_000_123456789 + i, 1_600_000_000_987654321 + i), follow_symlinks=False)
    git(w, "update-index", "-q", "--refresh", ok=False)
    return w, commits


def files(d):
    out = {}
    for top, dirs, names in os.walk(d):
        for n in dirs + names + (["."] if top == str(d) else []):
            f = os.path.join(top, n)
            s = os.lstat(f)
            body = os.readlink(f) if os.path.islink(f) else open(f, "rb").read() if os.path.isfile(f) else ""
            out[os.path.relpath(f, d)] = (stat.filemode(s.st_mode), body, s.st_mtime_ns, s.st_ino)
    return out


def whole(r, w):
    """Everything of one worktree: its files, its own git folder, its branch and what git says about both."""
    admin = Path(git(w, "rev-parse", "--absolute-git-dir"))
    out = {f"file {k}": v for k, v in files(w).items()}
    out |= {f"git {k}": v[1] for k, v in files(admin).items() if v[0][0] == "-"}
    out["refs"] = git(w, "for-each-ref", "--format=%(refname) %(objectname)")
    head = re.match("ref: (.*)", out["git HEAD"].decode())
    if head:
        out["branch reflog"] = git(r, "reflog", "show", "--format=%H %gd %gs", "--date=unix", head[1], "--", ok=False)
    out["registered"] = [e for e in git(r, "worktree", "list", "--porcelain", "-z").split("\0\0") if f"worktree {w}\0" in e + "\0"]
    out["settings"] = git(r, "config", "--list")
    return out


def back(before, r, w, what=""):
    """The worktree is as it was. The reflog of its HEAD may have grown."""
    before, after = dict(before), whole(r, w)
    old, new = before.pop("git logs/HEAD"), after.pop("git logs/HEAD")
    assert new.startswith(old), f"{what}: the reflog of HEAD lost something"
    wrong = {k: (after.get(k), before.get(k)) for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    same(wrong, {}, f"{what}: what differs, now and before")


def exist(r, commits, what=""):
    for c in commits:
        assert not run_git_fails(r, "cat-file", "-e", c), f"{what}: commit {c} is lost"


def has_branch(r, name):
    return not run_git_fails(r, "show-ref", "--verify", "-q", f"refs/heads/{name}")


def trash(p):
    return answer(p, "trash")["trash"]


def in_trash(t):
    """Where the trash holds it."""
    return Path(t["repo"]) / ".git/worktree-trash" / t["id"]


def without_private_ref(w):
    """gc deletes what only a private ref of a worktree in its place holds. That is git's own fault and would look like ours."""
    git(w, "update-ref", "-d", "refs/worktree/mine")


def attack(r):
    git(r, "worktree", "prune", "--expire=now"), git(r, "gc", "-q", "--prune=now")


# The real event


@check("live", "a worktree full of everything goes to the trash, survives what git does to it, and comes back identical")
def remove_and_restore():
    p = place("remove_and_restore")
    r = repo(p / "r")
    git(r, "config", "branch.feat/login.description", "mine")
    w, commits = full(r, "login", "feat/login")
    beside, _ = full(r, "beside", at=p / "beside")
    without_private_ref(beside)
    want, neighbour, seen = whole(r, w), whole(r, beside), listed(p)[str(w)]
    same(set(kinds(seen)), {"changed", "untracked", "ignored", "hidden", "commits"}, "the fixture")

    untouched = snapshot(p)
    doc = answer(p, "remove", "login", code=1)
    same((set(doc), doc["blockers"]), ({"error", "blockers"}, seen["blockers"]))
    same({k for k, v in snapshot(p).items() if untouched.get(k) != v}, set(), "a refusal changes nothing")

    began = int(time.time())
    doc = answer(p, "remove", "login", "--force")
    same((set(doc), doc["forced"], doc["purged"]), ({"removed", "forced", "purged"}, seen["blockers"], []))
    t = doc["removed"]
    assert began <= t["time"] <= time.time(), t
    head = want["branch reflog"].split()[0]
    same({k: t[k] for k in t if k not in ("id", "time")}, dict(repo=str(r), path=str(w), branch="feat/login", head=head, size=None))
    assert not os.path.lexists(w) and not has_branch(r, "feat/login")
    same(files(in_trash(t)), {k.removeprefix("file "): v for k, v in want.items() if k.startswith("file ")}, "the files in the trash")
    same(git(r, "status", "--porcelain"), "")
    same(set(listed(p)), {str(beside)})
    same([{**x, "size": None} for x in trash(p)], [t])

    attack(r)
    git(r, "clean", "-qffdx")
    worktree(r, "login", "-b", "feat/login"), git(r, "worktree", "remove", w), git(r, "update-ref", "-d", "refs/heads/feat/login")
    attack(r)
    same(answer(p, "restore", t["id"]), {"path": str(w), "branch": "feat/login"})
    back(want, r, w)
    exist(r, commits)
    same(listed(p)[str(w)], seen)
    same(answer(p, "trash"), {"trash": [], "purged": []})
    back(neighbour, r, beside, "the one beside it")


@check("live", "a program that sits in the worktree or comes at the last moment keeps it, also from --force")
def program_inside():
    p = place("program_inside")
    r = repo(p / "r")
    w = worktree(r, "w")
    commit(w, "deep/x"), git(r, "merge", "-q", "--no-ff", "--no-edit", "w")
    want = whole(r, w)
    with started() as start:
        pid = start(":", w / "deep")
        for force in ([], ["--force"]):
            doc = answer(p, "remove", "w", *force, code=1)
            same(doc["blockers"], [{"kind": "busy", "names": [f"sleep {pid}"]}])
            assert "sleep" in doc["error"] and str(pid) in doc["error"], doc["error"]
            text = wtt(p, "remove", "w", *force)
            same((text.returncode, text.stdout), (1, b""))
            assert "sleep" in text.stderr.decode() and str(pid) in text.stderr.decode(), text.stderr
        same(whole(r, w), want)
        # The caller's own shell counts as well.
        out = lib.run(["/bin/sh", "-c", f"echo $$; '{lib.WTT}' remove w --json; :"], w, {"WTT_ROOT": str(p)}).stdout.decode().split("\n")
        assert f"sh {out[0]}" in kinds(json.loads(out[1]))["busy"], out
    # This one enters right after the last look before the move. It is a child of nobody here, as a real one would be.
    write(p / "bin/lsof", f"""#!/bin/sh
/usr/sbin/lsof "$@"; code=$?
if [ -e '{r}/.git/worktrees/w/locked' ] && [ ! -e '{p}/pid' ]; then
  cd '{w}/deep' && (/bin/sleep 300 > /dev/null 2>&1 < /dev/null & echo $! > '{p}/pid')
fi
exit $code
"""), (p / "bin/lsof").chmod(0o755)
    try:
        doc = answer(p, "remove", "w", "--force", code=1, env={"PATH": f"{p}/bin:{lib.ENV['PATH']}"})
        same(kinds(doc), {"busy": [f"sleep {int((p / 'pid').read_text())}"]})
        back(want, r, w, "put back")
        same(trash(p), [])
    finally:
        if (p / "pid").exists():
            os.kill(int((p / "pid").read_text()), signal.SIGKILL)
    time.sleep(0.2)
    same(answer(p, "remove", "w")["forced"], [])


class Cut:
    """git and lsof that write down their calls, and that kill the wtt that called them before or after a chosen one."""

    def __init__(self, p):
        self.log = p / "calls"
        for name, real in (("git", "/usr/bin/git"), ("lsof", "/usr/sbin/lsof")):
            write(p / "bin" / name, f"""#!/bin/sh
echo "{name} $(printf '%s ' "$@" | tr '\\n' ' ')" >> '{self.log}'
n=$(wc -l < '{self.log}')
if [ $n -eq $CUT ]; then
  [ $WHEN = after ] && {real} "$@" > /dev/null 2>&1
  kill -9 $PPID
  exit 1
fi
exec {real} "$@"
"""), (p / "bin" / name).chmod(0o755)
        self.env = {"PATH": f"{p}/bin:{lib.ENV['PATH']}", "WTT_JOBS": "1"}

    def __call__(self, p, *args, at=0, when="before"):
        self.log.unlink(missing_ok=True)
        r = wtt(p, *args, "--json", env=self.env | {"CUT": str(at), "WHEN": when})
        same(r.returncode, -signal.SIGKILL if at else 0, f"{args} cut {when} call {at}: {r.stdout.decode()} {r.stderr.decode()}")
        return self.log.read_text().splitlines()

    @staticmethod
    def points(calls, first):
        """Before and after every call that changes something or looks for programs, from the first one that matches."""
        start = next(i for i, c in enumerate(calls) if first in c)
        changing = [i for i, c in enumerate(calls) if i >= start and re.search("^lsof| update-ref | symbolic-ref | worktree (?!list)", c)]
        return [(i + 1, when) for i in changing for when in ("before", "after")] + [(len(calls), "after")]


def find(p, w):
    """The one place where a cut-off worktree is: None if it is listed, else its id in the trash."""
    live = [x for x in listed(p) if x == str(w)]
    held = [t for t in trash(p) if t["path"] == str(w)]
    same(len(live) + len(held), 1, f"listed {live}, in the trash {held}")
    return held[0]["id"] if held else None


def recover(p, r, w, want, commits, again, what):
    """After a cut, and after git's own cleaning, the same command or the other one finishes the job."""
    attack(r)
    id = find(p, w)
    if again == "remove":
        done = wtt(p, "remove", w.name, "--force")
        id = find(p, w)
        assert id, f"{what}: not removed after all: {done.stderr.decode()}"
        assert not has_branch(r, w.name), what
        attack(r)
    if id or "locked" in str(whole(r, w)["registered"]):
        same(answer(p, "restore", id or w.name)["path"], str(w), what)
    back(want, r, w, what)
    exist(r, commits, what)
    same(trash(p), [], what)


@check("live", "a removal killed at any step leaves the worktree in place or restorable, and running it again ends it")
def kill_remove():
    p = place("kill_remove")
    r = repo(p / "r")
    w, commits = full(r, "w")
    without_private_ref(w), commits.pop(2)
    want, cut = whole(r, w), Cut(p)
    calls = cut(p, "remove", "w", "--force")
    answer(p, "restore", trash(p)[0]["id"])
    back(want, r, w, "not killed")
    points = cut.points(calls, "worktree lock")
    assert len(points) >= 9, calls
    for i, (at, when) in enumerate(points):
        for again in ("restore", "remove") if i % 4 == 0 else (("restore", "remove")[i // 2 % 2],):
            cut(p, "remove", "w", "--force", at=at, when=when)
            recover(p, r, w, want, commits, again, f"killed {when} {calls[at - 1]!r}, then {again}")


@check("live", "a restore killed at any step can be run again, and a removal still works after it")
def kill_restore():
    p = place("kill_restore")
    r = repo(p / "r")
    w, commits = full(r, "w")
    without_private_ref(w), commits.pop(2)
    want, cut = whole(r, w), Cut(p)
    remove = lambda: answer(p, "remove", "w", "--force")["removed"]["id"]
    calls = cut(p, "restore", remove())
    back(want, r, w, "not killed")
    points = cut.points(calls, "update-ref")
    assert len(points) >= 5, calls
    for i, (at, when) in enumerate(points):
        cut(p, "restore", remove(), at=at, when=when)
        again = ("restore", "remove")[i // 2 % 2]
        recover(p, r, w, want, commits, again, f"killed {when} {calls[at - 1]!r}, then {again}")


@check("live", "a SIGKILL at a random moment loses nothing either")
def kill_any_time():
    p = place("kill_any_time")
    r = repo(p / "r")
    w, commits = full(r, "w")
    without_private_ref(w), commits.pop(2)
    want, seed = whole(r, w), int(os.environ.get("SEED", time.time()))
    rng, remove = random.Random(seed), ["remove", "w", "--force"]
    t = time.time()
    id = answer(p, *remove)["removed"]["id"]
    length = time.time() - t
    answer(p, "restore", id)
    for i in range(10):
        args = remove if i % 3 else ["restore", answer(p, *remove)["removed"]["id"]]
        after = rng.uniform(0.3 if i % 3 else 0, 1) * length
        x = subprocess.Popen([lib.WTT, *args], cwd=p, env={**lib.ENV, "WTT_ROOT": str(p)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(after)
        x.kill(), x.wait()
        time.sleep(0.3)  # a git that it had started may still end its work
        recover(p, r, w, want, commits, rng.choice(["restore", "remove"]), f"seed {seed}, {args[0]} killed after {after:.2f} s")
