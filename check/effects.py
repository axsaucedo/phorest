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
from lib import answer, cells, check, commit, executable, git, kinds, listed, on_terminal, place, repo, same, worktree, write, phorest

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
    executable(w / "run.sh", "#!/bin/sh\n")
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
    # git gc writes the file again and puts a tab behind an entry that has no message.
    old, new = (x.pop("git logs/HEAD", b"").replace(b"\t\n", b"\n") for x in (before, after))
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
            text = phorest(p, "remove", "w", *force)
            same((text.returncode, text.stdout), (1, b""))
            assert "sleep" in text.stderr.decode() and str(pid) in text.stderr.decode(), text.stderr
        same(whole(r, w), want)
        # The caller's own shell counts as well.
        out = lib.run(["/bin/sh", "-c", f"echo $$; '{lib.PHOREST}' remove w --json; :"], w, {"PHOREST_ROOT": str(p)}).stdout.decode().split("\n")
        assert out[0] in [n.split()[-1] for n in kinds(json.loads(out[1]))["busy"]], out
    # This one enters right after the last look before the move. It is a child of nobody here, as a real one would be.
    executable(p / "bin/lsof", f"""#!/bin/sh
/usr/sbin/lsof "$@"; code=$?
if [ -e '{r}/.git/worktrees/w/locked' ] && [ ! -e '{p}/pid' ]; then
  cd '{w}/deep' && (/bin/sleep 300 > /dev/null 2>&1 < /dev/null & echo $! > '{p}/pid')
fi
exit $code
""")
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
    """git and lsof that write down their calls, and that kill the phorest that called them before or after a chosen one."""

    def __init__(self, p):
        self.log = p / "calls"
        for name, real in (("git", "/usr/bin/git"), ("lsof", "/usr/sbin/lsof")):
            executable(p / "bin" / name, f"""#!/bin/sh
echo "{name} $(printf '%s ' "$@" | tr '\\n' ' ')" >> '{self.log}'
n=$(wc -l < '{self.log}')
if [ $n -eq $CUT ]; then
  [ $WHEN = after ] && {real} "$@" > /dev/null 2>&1
  kill -9 $PPID
  exit 1
fi
exec {real} "$@"
""")
        self.env = {"PATH": f"{p}/bin:{lib.ENV['PATH']}", "PHOREST_JOBS": "1"}

    def __call__(self, p, *args, at=0, when="before"):
        self.log.unlink(missing_ok=True)
        r = phorest(p, *args, "--json", env=self.env | {"CUT": str(at), "WHEN": when})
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
        done = phorest(p, "remove", w.name, "--force")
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


@check("live", "restore puts back each part by itself: folder, branch, HEAD and reflog, whichever of them are back already")
def restore_parts():
    from itertools import product

    p = place("restore_parts")
    r = repo(p / "r")
    w, commits = full(r, "w")
    without_private_ref(w), commits.pop(2)
    want, log, wrong = whole(r, w), r / ".git/logs/refs/heads/w", []
    entries = log.read_bytes()
    for i, state in enumerate(product((False, True), repeat=4)):
        folder, branch, head, reflog = state
        t = answer(p, "remove", "w", "--force")["removed"]
        at, admin = in_trash(t), note(t).parent
        # By hand, as whoever stopped half way or helped along would leave it.
        if branch:
            git(r, "-c", "core.logAllRefUpdates=false", "update-ref", "refs/heads/w", t["head"])
        if head:
            git(at, "symbolic-ref", "HEAD", "refs/heads/w")
        if reflog:
            log.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(admin / "wtt-reflog", log)
        if folder:
            at.rename(w)
        what = "back already: " + ", ".join(n for n, on in zip(("folder", "branch", "HEAD", "reflog"), state) if on)
        same(answer(p, "restore", "w" if i % 3 else t["id"]), {"path": str(w), "branch": "w"}, what)
        try:
            back(want, r, w, what)
            same(trash(p), [])
        except AssertionError as e:
            # One state that fails must not hide the others, so it is set right by hand.
            wrong.append(f"{what}: {str(e)[:300]}")
            has_branch(r, "w") or git(r, "-c", "core.logAllRefUpdates=false", "update-ref", "refs/heads/w", t["head"])
            git(w, "symbolic-ref", "HEAD", "refs/heads/w"), log.parent.mkdir(parents=True, exist_ok=True), log.write_bytes(entries)
    same(wrong, [])
    exist(r, commits)


@check("live", "a restore leaves alone what somebody did since: a HEAD that moved on, and a branch at another commit")
def restore_after_work():
    p = place("restore_after_work")
    r = repo(p / "r")
    for name in ("in-place", "in-trash"):
        w, _ = full(r, name)
        without_private_ref(w)
        t = answer(p, "remove", name, "--force")["removed"]
        at = in_trash(t)
        if name == "in-place":
            at.rename(w)
            at = w
            # The branch is made again elsewhere, at another commit: that is in the way, as it is for one in the trash.
            git(r, "branch", name, "main")
            before = snapshot(p)
            assert name in answer(p, "restore", t["id"], code=1)["error"]
            same({k for k, v in snapshot(p).items() if before.get(k) != v}, set())
            git(r, "branch", "-qD", name)
        git(at, "commit", "-q", "--allow-empty", "--only", "-m", "on no branch")
        mine, held = git(at, "rev-parse", "HEAD"), files(at)
        same(answer(p, "restore", t["id"]), {"path": str(w), "branch": None})
        same((git(w, "rev-parse", "HEAD"), git(r, "rev-parse", f"refs/heads/{name}")), (mine, t["head"]), name)
        same(files(w), held, name)
        same(trash(p), [])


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
        x = subprocess.Popen([lib.PHOREST, *args], cwd=p, env={**lib.ENV, "PHOREST_ROOT": str(p)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(after)
        x.kill(), x.wait()
        time.sleep(0.3)  # a git that it had started may still end its work
        recover(p, r, w, want, commits, rng.choice(["restore", "remove"]), f"seed {seed}, {args[0]} killed after {after:.2f} s")


# Refusals


@check("live", "every kind of blocker is refused with nothing changed, and --force passes only those that ADR-001 lets it")
def blockers():
    p = place("blockers")
    r = repo(p / "r")
    git(r, "submodule", "-q", "add", repo(p / "lib"), "sub"), git(r, "commit", "-qm", "sub")
    names = "changed untracked ignored hidden commits submodule operation locked nested missing unknown busy other".split()
    ws = {n: worktree(r, n) for n in names if n != "other"}
    write(ws["changed"] / "a.txt", "edit\n"), write(ws["untracked"] / "u"), write(ws["ignored"] / ".env"), commit(ws["commits"], "c")
    git(ws["hidden"], "update-index", "--skip-worktree", "a.txt"), write(ws["hidden"] / "a.txt", "edit\n")
    git(ws["submodule"], "submodule", "-q", "update", "--init")
    git(ws["operation"], "bisect", "start", "HEAD", "HEAD~")
    git(r, "worktree", "lock", "--reason", "mine", ws["locked"])
    worktree(r, "inner", at=ws["nested"] / "logs/inner")
    shutil.rmtree(ws["missing"])
    write(ws["unknown"] / "shut/x"), (ws["unknown"] / "shut").chmod(0)
    git(r, "checkout", "-q", "-b", "side")
    ws["main-branch"] = worktree(r, "main-branch", "-q", start="main")
    ws["r"] = r
    want = {n: {n} for n in ws} | {"nested": {"nested", "ignored"}, "main-branch": {"main"}, "r": {"main", "nested"}}
    fixed = {"locked", "nested", "missing", "unknown", "busy", "main-branch", "r"}
    with started() as start:
        start(":", ws["busy"])
        (ws["unknown"] / "shut").chmod(0o755)
        before = snapshot(p)
        (ws["unknown"] / "shut").chmod(0)
        seen = listed(p, "--all")
        for n, w in ws.items():
            for force in [[], ["--force"]] if n in fixed else [[]]:
                doc = answer(p, "remove", w, *force, code=1)
                same((set(doc), doc["blockers"]), ({"error", "blockers"}, seen[str(w)]["blockers"]), n)
                assert want[n] <= set(kinds(doc)), (n, doc)
                text = phorest(p, "remove", w, *force).stderr.decode()
                assert len(text) > 40 and ("--force" in text) == (n not in fixed and not force), (n, text)
        (ws["unknown"] / "shut").chmod(0o755)
        changed = {k for k, v in snapshot(p).items() if before.get(k) != v and Path(k) != ws["unknown"] / "shut"}
        same(changed, set(), "nothing has changed")
    for n in set(names) - fixed - {"other"}:
        w = ws[n]
        was = whole(r, w)
        doc = answer(p, "remove", n, "--force")
        same(doc["forced"], seen[str(w)]["blockers"], n)
        assert not w.exists()
        attack(r)
        answer(p, "restore", doc["removed"]["id"])
        back(was, r, w, n)
    # What the text names is what goes.
    assert "u" in phorest(p, "remove", "untracked", "--force").stdout.decode().split()


@check("live", "a worktree on another disk than its git folder is refused, also with --force")
def remove_other_disk():
    p = place("remove_other_disk")
    r = repo(p / "r")
    image, disk = p / "image.dmg", p / "disk"
    disk.mkdir()
    for args in (["create", "-size", "10m", "-fs", "HFS+", "-volname", "phorest-check", image], ["attach", "-nobrowse", "-mountpoint", disk, image]):
        same(lib.run(["hdiutil", args[0], "-quiet", *args[1:]], p).returncode, 0)
    try:
        w = worktree(r, "far", at=disk / "far")
        want = whole(r, w)
        same(kinds(answer(p, "remove", "far", "--force", code=1)), {"other-disk": [str(w)]})
        same(whole(r, w), want)
    finally:
        same(lib.run(["hdiutil", "detach", "-quiet", "-force", disk], p).returncode, 0)


@check("rule", "a restore overwrites nothing: whatever is at the path or has the name of the branch, it refuses and changes nothing")
def restore_refused():
    p = place("restore_refused")
    r = repo(p / "r")
    w, commits = full(r, "w")
    want = whole(r, w)
    id = answer(p, "remove", "w", "--force")["removed"]["id"]

    def refused(what, *words):
        before = snapshot(p)
        doc = answer(p, "restore", id, code=1)
        same(set(doc), {"error"}, what)
        assert all(x in doc["error"] for x in words), (what, doc)
        assert phorest(p, "restore", id).returncode == 1
        same({k for k, v in snapshot(p).items() if before.get(k) != v}, set(), what)

    w.mkdir(), refused("an empty folder", str(w)), w.rmdir()
    write(w, "mine\n"), refused("a file", str(w)), w.unlink()
    w.symlink_to("/nowhere/at/all"), refused("a dangling link", str(w)), w.unlink()
    git(r, "branch", "w", "main"), refused("the branch at another commit", "branch", "w"), git(r, "branch", "-qD", "w")
    git(r, "branch", "w/deeper"), refused("a branch that needs the name as a folder", "branch"), git(r, "branch", "-qD", "w/deeper")
    worktree(r, "w"), refused("a new worktree with the same name", str(w)), git(r, "worktree", "remove", w), git(r, "branch", "-qD", "w")
    same(set(answer(p, "restore", "nothing", code=1)), {"error"})
    # The same commit is not another one. What the new branch has in its reflog stays behind the old entries.
    tip = trash(p)[0]["head"]
    git(r, "branch", "w", tip)
    answer(p, "restore", id)
    log = git(r, "reflog", "show", "--format=%H", "w", "--").split()
    same((log[0], set(want["branch reflog"].split()) & set(log) >= {tip}), (tip, True))
    exist(r, commits[:2])
    same({k: v for k, v in whole(r, w).items() if k.startswith("file ")}, {k: v for k, v in want.items() if k.startswith("file ")})


@check("live", "the command that a refused restore names does what it says, also with a quote in the folder and in the branch")
def named_command():
    p = place("named_command")
    r = repo(p / "it's")
    odd = "x';touch${IFS}MARKER;'"
    git(r, "worktree", "add", "-q", "-b", odd, p / "w")
    commit(p / "w", "work")
    id = answer(p, "remove", "w", "--force")["removed"]["id"]
    paste = p / "paste"
    paste.mkdir()

    def follow():
        said = answer(p, "restore", id, code=1)["error"]
        line = re.search(r"git -C .*(?:NEW-NAME|--detach)", said, re.S)[0]
        done = subprocess.run(["sh", "-c", line], cwd=paste, env=lib.ENV, capture_output=True, text=True)
        same((done.returncode, os.listdir(paste)), (0, []), (line, done.stderr))

    git(r, "branch", odd, "main"), follow(), git(r, "branch", "-qD", "NEW-NAME")
    git(r, "branch", odd + "/deeper"), follow(), git(r, "branch", "-qD", "NEW-NAME")
    git(r, "worktree", "add", "-q", "-b", odd, p / "it's too", trash(p)[0]["head"]), follow()
    answer(p, "restore", id)


# The state that git ends in


@check("live", "a clean merged worktree ends as after git worktree remove and git branch -D, but for the trash")
def twins():
    p = place("twins")
    dates = {f"GIT_{x}_DATE": "1700000000 +0000" for x in ("AUTHOR", "COMMITTER")}

    def made(name):
        r = repo(p / name / "r")
        for n in ("w", "stay"):
            w = worktree(r, n)
            write(w / n), git(w, "add", n), git(w, "commit", "-qm", n, env=dates)
        git(r, "merge", "-q", "--no-ff", "--no-edit", "w", env=dates)
        write(r / ".github/worktrees/w/node_modules/x")
        write(r / "untracked"), write(r / "a.txt", "edit\n")
        return r

    def state(r):
        out = {"refs": git(r, "for-each-ref"), "status": git(r, "status", "--porcelain", "--branch"), "settings": git(r, "config", "--list", "--local"),
               "worktrees": git(r, "worktree", "list", "--porcelain").replace(str(r), "R"), "fsck": git(r, "fsck", "--no-dangling")}
        shown = lambda f: f.is_file() and not {"objects", "logs", "index", "COMMIT_EDITMSG"} & set(f.parts) and "worktrees/stay" not in str(f)
        return out | {str(f.relative_to(r)): f.read_bytes().replace(str(r).encode(), b"R") for f in r.rglob("*") if shown(f)}

    def twin(a, b, what):
        same({k: (a.get(k), b.get(k)) for k in a.keys() | b.keys() if a.get(k) != b.get(k)}, {}, what)

    ours, plain = made("ours"), made("plain")
    twin(state(ours), state(plain), "the twins")
    same(run_git_fails(plain, "worktree", "remove", ".github/worktrees/w"), False, "git asks nothing for a clean one")
    git(plain, "branch", "-qD", "w")
    same(answer(p / "ours", "remove", "w")["forced"], [])
    with_trash = {k: v for k, v in state(ours).items() if "/worktree-trash/" not in k and "/worktrees/w/" not in k}
    entries = with_trash["worktrees"].split("\n\n")
    with_trash["worktrees"] = "\n\n".join(e.rstrip("\n") for e in entries if "/worktree-trash/" not in e) + "\n"
    twin(with_trash, state(plain), "but for the trash")
    answer(p / "ours", "trash", "--purge", "--days", "0")
    twin(state(ours), state(plain), "after the purge there is no difference at all")


# Awkward worktrees


@check("live", "a submodule comes back with its edits, its ignored files and its own commits")
def submodule():
    p = place("submodule")
    r = repo(p / "r")
    git(r, "submodule", "-q", "add", repo(p / "lib"), "sub"), git(r, "commit", "-qm", "sub")
    w = worktree(r, "w")
    git(w, "submodule", "-q", "update", "--init")
    own = commit(w / "sub", "own")
    write(w / "sub/a.txt", "edit\n"), write(w / "sub/.env")
    want, inside = whole(r, w), git(w / "sub", "status", "--porcelain", "--ignored")
    same(set(kinds(answer(p, "remove", "w", code=1))), {"changed", "submodule"})
    id = answer(p, "remove", "w", "--force")["removed"]["id"]
    attack(r)
    answer(p, "restore", id)
    back(want, r, w)
    same(git(w / "sub", "status", "--porcelain", "--ignored"), inside)
    same(git(w / "sub", "cat-file", "-t", own), "commit")


@check("live", "a rebase and a bisect in progress come back, and git goes on with them")
def operations():
    p = place("operations")
    r = repo(p / "r")
    git(r, "config", "core.logAllRefUpdates", "false")  # so that no reflog holds the commits
    a, b = worktree(r, "re/base"), worktree(r, "bisect")
    edit(a, "line 5\n", "line 5 mine\n"), commit(a, "2"), edit(r, "line 5\n", "line 5 main\n")
    tips = [git(a, "rev-parse", "HEAD")] + [commit(b, str(i)) for i in range(5)][-1:]
    git(a, "rebase", "main", ok=False), git(b, "bisect", "start", "HEAD", "HEAD~4")
    want = [whole(r, x) for x in (a, b)]
    ids = []
    for x, name in ((a, "re/base"), (b, "bisect")):
        doc = answer(p, "remove", name, "--force")
        assert "operation" in kinds({"blockers": doc["forced"]})
        same((doc["removed"]["branch"], has_branch(r, name)), (name, False))
        ids.append(doc["removed"]["id"])
    attack(r)
    exist(r, tips)
    for id in ids:
        answer(p, "restore", id)
    for x, w in zip((a, b), want):
        back(w, r, x, x.name)
    write(a / "a.txt", "solved\n"), git(a, "add", "a.txt"), git(a, "rebase", "--continue")
    same((git(a, "branch", "--show-current"), git(a, "log", "--format=%s", "main..")), ("re/base", "add 2\nedit"))
    git(b, "bisect", "good"), git(b, "bisect", "reset")
    same((git(b, "branch", "--show-current"), git(b, "rev-parse", "HEAD")), ("bisect", tips[1]))


@check("live", "detached, without a commit, without a reflog and with relative paths: each comes back as it was")
def other_shapes():
    p = place("other_shapes")
    r, s, u = repo(p / "r"), repo(p / "s"), repo(p / "u")
    d, o = worktree(r, "d", "--detach"), worktree(r, "o")
    lone = commit(d, "lone")
    git(o, "checkout", "-q", "--orphan", "fresh")
    git(s, "config", "worktree.useRelativePaths", "true"), git(u, "config", "core.logAllRefUpdates", "false")
    rel, bare = worktree(s, "deep/er/rel"), worktree(u, "bare")
    commit(rel, "x"), commit(bare, "x")
    assert (rel / ".git").read_text().startswith("gitdir: .."), "the fixture"
    for q, w in ((r, d), (r, o), (s, rel), (u, bare)):
        want = whole(q, w)
        doc = answer(p, "remove", w, "--force")
        same(doc["removed"]["branch"], {d: None, o: "fresh"}.get(w, w.name if w != rel else "deep/er/rel"))
        attack(q)
        same(git(q, "worktree", "list", "--porcelain").count("prunable"), 0)
        answer(p, "restore", doc["removed"]["id"])
        if w == rel:  # a pointer with a relative path has to be written, so that one is a new file
            now = files(w)[".git"]
            same(now[:3], want["file .git"][:3])
            want["file .git"] = now
        back(want, q, w, w.name)
    exist(r, [lone])


@check("live", "other worktrees keep what they are, also where git worktree repair would write into them")
def others_untouched():
    p = place("others_untouched")
    r, s = repo(p / "r"), repo(p / "s")
    w, gone = worktree(r, "w"), worktree(r, "gone")
    shutil.rmtree(gone)
    foreign = worktree(s, "foreign", at=gone)  # a worktree of another repository, where one of this was
    want = files(foreign)
    id = answer(p, "remove", "w")["removed"]["id"]
    answer(p, "restore", id)
    same(files(foreign), want)
    same(git(foreign, "branch", "--show-current"), "foreign")
    # The reference: git's own repair takes that folder away from the other repository.
    git(r, "worktree", "repair")
    assert files(foreign) != want


@check("live", "a branch that another worktree has, or that moves during the removal, stays")
def branch_stays():
    p = place("branch_stays")
    r = repo(p / "r")
    w, v = worktree(r, "w"), worktree(r, "v")
    second = worktree(r, "second", "-f", start="w")
    same(git(second, "branch", "--show-current"), "w")
    doc = answer(p, "remove", second)
    assert has_branch(r, "w")
    same(git(w, "status", "--porcelain", "--branch"), "## w")
    answer(p, "restore", doc["removed"]["id"])
    same(git(second, "branch", "--show-current"), "w")
    # Somebody moves the branch right before git is told to delete it.
    executable(p / "bin/git", f"""#!/bin/sh
case "$*" in *"update-ref -d refs/heads/v"*) /usr/bin/git -C '{r}' update-ref refs/heads/v $NEW;; esac
exec /usr/bin/git "$@"
""")
    new = git(v, "commit-tree", "-m", "by somebody else", "-p", "HEAD", "HEAD^{tree}")
    phorest(p, "remove", "v", env={"PATH": f"{p}/bin:{lib.ENV['PATH']}", "NEW": new})
    same(git(r, "rev-parse", "refs/heads/v"), new)


@check("live", "two phorest at once on one repository wait for each other, and a worktree goes only once")
def two_at_once():
    p = place("two_at_once")
    r = repo(p / "r")
    a, b = full(r, "a")[0], full(r, "b")[0]
    without_private_ref(a), without_private_ref(b)
    want = {str(w): whole(r, w) for w in (a, b)}
    start = lambda *args: subprocess.Popen([lib.PHOREST, *args, "--json"], cwd=p, env={**lib.ENV, "PHOREST_ROOT": str(p)}, stdout=subprocess.PIPE)
    done = [(x.communicate()[0], x.returncode) for x in [start("remove", n, "--force") for n in ("a", "a")]]
    same(sorted(code for _, code in done), [0, 1], done)
    answer(p, "restore", trash(p)[0]["id"])
    done = [(json.loads(x.communicate()[0]), x.returncode) for x in [start("remove", n, "--force") for n in ("a", "b")]]
    same([code for _, code in done], [0, 0], done)
    same({t["path"] for t in trash(p)}, set(want))
    done = [x.communicate() and x.returncode for x in [start("restore", d["removed"]["id"]) for d, _ in done]]
    same(done, [0, 0])
    for w in (a, b):
        back(want[str(w)], r, w, w.name)


# Forms of use


@check("rule", "remove and restore take a name, a branch, REPO/NAME or a path, with the options anywhere")
def forms():
    p = place("forms")
    r, s = repo(p / "shop"), repo(p / "store")
    w = worktree(r, "login", "-b", "feat/sign-in")
    other, dash = worktree(r, "other"), worktree(s, "-x", "-b", "dash", at=p / "-x")
    write(w / "deep/file"), git(w, "add", "."), git(w, "commit", "-qm", "x"), git(r, "merge", "-q", "--no-ff", "--no-edit", "feat/sign-in")
    write(p / "elsewhere/x")
    (p / "elsewhere/link").symlink_to(w)
    twice = worktree(r, "twice"), worktree(s, "twice")
    forms = [
        (["remove", "login"], p), (["remove", "feat/sign-in"], p), (["remove", "shop/login"], p), (["--force", "remove", "login"], p),
        (["remove", "--force", "--", "login"], p), (["remove", w], p), (["remove", f"{w}/"], p), (["remove", "login/"], w.parent),
        (["remove", "../login"], other), (["remove", p / "elsewhere/link"], p), (["remove", "link/"], p / "elsewhere"),
        (["remove", "."], w), (["remove", ".."], w / "deep"), (["--", "remove", "login"], other / ".."),
    ]
    # --json comes first, since nothing behind -- is an option.
    ask = lambda args, cwd: json.loads(phorest(p, "--json", *args, cwd=cwd).stdout)
    for args, cwd in forms:
        doc = ask(args, cwd)
        same((doc.get("error"), doc.get("removed", {}).get("path"), w.exists()), (None, str(w), False), str(args))
        id = doc["removed"]["id"]
        same(ask(["restore", id] if cwd == p else ["restore", "--", id], p / "elsewhere")["path"], str(w))
    for word, cwd in (("logi", p), ("LOGIN", p), ("deep", w), (w / "deep", p), (".", w / "deep"), ("nowhere", p), (p, p), ("", p)):
        assert "error" in answer(p, "remove", word, cwd=cwd, code=1), word
        assert w.exists()
    same(set(answer(p, "remove", "twice", code=1)["matches"]), set(map(str, twice)))
    t = ask(["remove", "--", "-x"], p)["removed"]
    same(t["path"], str(dash))
    assert re.fullmatch(r"[\w.][\w.-]*", t["id"]), t["id"]
    same(ask(["restore", "--", t["id"]], p)["path"], str(dash))
    for args in (["remove"], ["remove", "a", "b"], ["remove", "a", "--yes"], ["restore"], ["restore", "a", "--force"], ["clean", "x"], ["clean", "--force"],
                 ["trash", "x"], ["trash", "--days", "3"], ["trash", "--purge", "--days"], ["trash", "--purge", "--days", "-1"],
                 ["trash", "--purge", "--days", "x"], ["trash", "--purge", "--days", "1.5"], ["trash", "--purge", "--days", "--json"]):
        answer(p, *args, code=2)


@check("live", "a lock reason that is not ours hides nothing, wherever the worktree lies")
def only_our_reason():
    p = place("only_our_reason")
    r = repo(p / "r")
    a, b, c = (worktree(r, n, at=r / ".git/worktree-trash" / n) for n in "abc")
    git(r, "worktree", "lock", "--reason", "on a stick", a), git(r, "worktree", "lock", b)
    same(set(listed(p)), {str(a), str(b), str(c)})
    same(trash(p), [])
    for n in "ab":
        same(set(kinds(answer(p, "remove", n, "--force", code=1))), {"locked"})
    answer(p, "trash", "--purge", "--days", "0")
    assert a.exists() and b.exists() and c.exists()


# The trash and its purge


def note(t):
    """The lock file that keeps what phorest knows about one in the trash."""
    return next(f for f in (Path(t["repo"]) / ".git/worktrees").glob("*/locked") if f'"{t["id"]}"' in f.read_text())


def age(t, days):
    f = note(t)
    old = f.read_text()
    f.write_text(old.replace(f'"time":{t["time"]}', f'"time":{int(time.time() - days * DAY) - 60}'))
    assert f.read_text() != old, old


def purged(t):
    """Neither the folder is left nor what git knew about it."""
    r = Path(t["repo"])
    listed_by_git = git(r, "worktree", "list", "--porcelain")
    return not os.path.lexists(in_trash(t)) and t["id"] not in listed_by_git and t["path"] not in listed_by_git


@check("live", "trash shows what it holds with its size on disk, and a purge takes what is older than it was told")
def purge_by_age():
    p = place("purge_by_age")
    r, s = repo(p / "r"), repo(p / "s")
    for n in ("a", "b", "c", "d"):
        write(worktree(r, n) / "logs/x", n * 50_000)
    worktree(s, "far"), worktree(r, "last")
    ts = {n: answer(p, "remove", n, "--force")["removed"] for n in ("a", "b", "c", "d", "far")}
    for n, days in dict(a=30, b=14, c=13, far=30).items():
        age(ts[n], days)
    got = answer(p, "trash")
    same((set(got), {t["id"] for t in got["trash"]}, got["purged"]), ({"trash", "purged"}, {t["id"] for t in ts.values()}, []))
    for t in got["trash"]:
        blocks = subprocess.run(["/usr/bin/du", "-s", in_trash(t)], capture_output=True, env={"BLOCKSIZE": "512"}).stdout.split()[0]
        same(t["size"], int(blocks) * 512)
    # At the end of a removal, and only in the repository that it touched.
    doc = answer(p, "remove", "last")
    same({t["id"] for t in doc["purged"]}, {ts["a"]["id"], ts["b"]["id"]})
    assert purged(ts["a"]) and purged(ts["b"]) and not purged(ts["c"]) and not purged(ts["far"])
    same([t["id"] for t in answer(p, "trash", "--purge")["purged"]], [ts["far"]["id"]])
    doc = answer(p, "trash", "--purge", "--days", "13")
    same(([t["id"] for t in doc["purged"]], {t["id"] for t in doc["trash"]}), ([ts["c"]["id"]], {ts["d"]["id"], trash(p)[0]["id"]} | {t["id"] for t in trash(p)}))
    same({t["path"] for t in doc["trash"]}, {ts["d"]["path"], str(r / ".github/worktrees/last")})
    text = phorest(p, "trash").stdout.decode()
    assert ts["d"]["id"] in text, text
    same(len(answer(p, "trash", "--purge", "--days", "0")["purged"]), 2)
    same(answer(p, "trash", "--purge", "--days", "99999999999999999999"), {"trash": [], "purged": []})
    same(git(r, "worktree", "list").count("\n"), 0)
    assert has_branch(r, "main") and git(r, "status", "--porcelain") == ""


@check("live", "a purge deletes nothing outside of the trash: not through links, and nothing in there that is not ours")
def purge_only_ours():
    p = place("purge_only_ours")
    r = repo(p / "r")
    write(p / "mine/deep/x"), (p / "mine/deep").chmod(0o555)
    w, v, m = worktree(r, "w"), worktree(r, "v"), worktree(r, "m")
    (w / "to-folder").symlink_to(p / "mine"), (w / "to-file").symlink_to(p / "mine/deep/x")
    write(w / "logs/shut/deep/x"), (w / "logs/shut/deep").chmod(0o555), (w / "logs/shut").chmod(0o500)
    write(w / "none/x"), (w / "none").chmod(0)
    (w / "none").chmod(0o700)
    tw, tv, tm = (answer(p, "remove", n, "--force")["removed"] for n in "wvm")
    (in_trash(tw) / "none").chmod(0)
    bin = r / ".git/worktree-trash"
    write(bin / "stray/x"), write(bin / "file")
    other = worktree(r, "other", at=bin / "other")
    # Somebody moved one away and left a link, and took one back by hand.
    in_trash(tv).rename(p / "moved"), in_trash(tv).symlink_to(p / "moved")
    git(r, "worktree", "move", "-f", "-f", in_trash(tm), p / "taken")
    keep = [p / "mine", bin / "stray", other, p / "moved", p / "taken"]
    before = [files(k) for k in keep]
    doc = phorest(p, "trash", "--purge", "--days", "0", "--json")
    same([t["id"] for t in json.loads(doc.stdout)["purged"]], [tw["id"]])
    assert purged(tw)
    same([files(k) for k in keep], before)
    assert (bin / "file").exists()
    same(git(p / "taken", "status", "--porcelain"), "")
    (p / "mine/deep").chmod(0o755)

    # The whole trash is a link to somewhere else.
    s = repo(p / "s")
    x = worktree(s, "x")
    (p / "outside").mkdir(), (s / ".git/worktree-trash").symlink_to(p / "outside")
    want = whole(s, x)
    assert "error" in answer(p, "remove", "x", code=1)
    back(want, s, x)
    same(os.listdir(p / "outside"), [])


@check("live", "what a program uses is not purged, nor anything when lsof gives no answer, and it stays whole")
def purge_in_use():
    p = place("purge_in_use")
    r = repo(p / "r")
    ws = {n: full(r, n)[0] for n in ("sits", "reads")} | {n: worktree(r, n) for n in ("free", "later")}
    [without_private_ref(ws[n]) for n in ("sits", "reads")]
    want = {n: whole(r, w) for n, w in ws.items()}
    ts = {n: answer(p, "remove", n, "--force")["removed"] for n in ("sits", "reads", "free")}
    # As the real lsof, but without an answer.
    executable(p / "bin/lsof", "#!/bin/sh\nexit 1\n")
    doc = answer(p, "trash", "--purge", "--days", "0", code=1, env={"PATH": f"{p}/bin:{lib.ENV['PATH']}"})
    same((doc["purged"], {t["id"] for t in doc["trash"]}), ([], {t["id"] for t in ts.values()}))
    assert "lsof" in doc["error"], doc["error"]
    with started() as start:
        pids = {"sits": start(":", in_trash(ts["sits"]) / "logs/deep"), "reads": start(f"exec 3<'{in_trash(ts['reads'])}/a.txt'", p)}
        doc = answer(p, "trash", "--purge", "--days", "0", code=1)
        same([t["id"] for t in doc["purged"]], [ts["free"]["id"]])
        for n, pid in pids.items():
            assert ts[n]["id"] in doc["error"] and str(pid) in doc["error"], doc["error"]
            same(files(in_trash(ts[n])), {k.removeprefix("file "): v for k, v in want[n].items() if k.startswith("file ")}, n)
        # At the end of a removal the old ones are left too, and the removal itself is done.
        [age(ts[n], 20) for n in pids]
        out = phorest(p, "remove", "later", "--json")
        same((out.returncode, json.loads(out.stdout)["purged"]), (0, []))
        assert all(ts[n]["id"] in out.stderr.decode() for n in pids), out.stderr
    answer(p, "restore", ts["sits"]["id"])
    # The branches of the other three are gone by now.
    want["sits"]["refs"] = "\n".join(l for l in want["sits"]["refs"].split("\n") if l.split("/")[-1].split()[0] not in ("reads", "free", "later"))
    back(want["sits"], r, ws["sits"], "still whole")
    same([t["id"] for t in answer(p, "trash", "--purge")["purged"]], [ts["reads"]["id"]], "tried again when nobody is there")


@check("live", "a purge that was cut off is ended by the next one, and what it had begun is not handed back as whole")
def purge_cut_off():
    p = place("purge_cut_off")
    r = repo(p / "r")
    cut = Cut(p)

    def one(name):
        w = worktree(r, name)
        for i in range(400):
            write(w / f"logs/{i % 20}/{i}")
        return w, whole(r, w), answer(p, "remove", name, "--force")["removed"]

    _, _, t = one("first")
    calls = cut(p, "trash", "--purge", "--days", "0")
    assert purged(t)
    at = next(i for i, c in enumerate(calls) if "worktree remove" in c) + 1
    steps = [lambda: cut(p, "trash", "--purge", "--days", "0", at=at, when=when) for when in ("before", "after")]

    def soon(wait):
        x = subprocess.Popen([lib.PHOREST, "trash", "--purge", "--days", "0"], cwd=p, env={**lib.ENV, "PHOREST_ROOT": str(p)}, stdout=subprocess.DEVNULL)
        end = time.time() + 30
        while x.poll() is None and time.time() < end and len(list((in_trash(t) / "logs").glob("*/*"))) > wait:
            pass
        x.kill(), x.wait()

    steps += [lambda: soon(399), lambda: soon(200), lambda: soon(1)]
    steps += [lambda: (in_trash(t) / ".git").unlink(), lambda: shutil.rmtree(in_trash(t))]
    when = "before"
    for i, step in enumerate(steps):
        w, want, t = one(f"w{i}")
        step(), time.sleep(0.2)
        when = "after"
        if not purged(t):
            again = phorest(p, "restore", t["id"], "--json")
            if again.returncode == 0:
                back(want, r, w, f"step {i}: restored although a purge had begun")
                answer(p, "remove", w, "--force")
        answer(p, "trash", "--purge", "--days", "0")
        same((purged(t), trash(p)), (True, []), f"step {i}")
    same(os.listdir(r / ".git/worktree-trash"), [])


# Clean


def calm(w):
    """Its HEAD last moved three days ago."""
    log = Path(git(w, "rev-parse", "--absolute-git-dir")) / "logs/HEAD"
    then = int(time.time()) - 3 * DAY
    log.write_text(re.sub(r"> \d+ ", f"> {then} ", log.read_text()))
    os.utime(log, (then, then))
    return log


@check("live", "clean shows the finished ones and changes nothing, and with --yes removes just those that nothing blocks")
def clean():
    p = place("clean")
    r, s = repo(p / "r"), repo(p / "s")
    names = "merged squashed gc recent dirty busy locked open".split()
    ws = {n: worktree(r, n) for n in names}
    for n, w in ws.items():
        commit(w, n)
    ws |= {"new": worktree(r, "new"), "detached": worktree(r, "detached", "--detach"), "far": worktree(s, "far")}
    commit(ws["far"], "far"), git(s, "merge", "-q", "--no-ff", "--no-edit", "far")
    for n in set(names) - {"open", "squashed"}:
        git(r, "merge", "-q", "--no-ff", "--no-edit", n)
    git(r, "merge", "-q", "--squash", "squashed"), git(r, "commit", "-qm", "squash")
    for n in set(ws) - {"recent"}:
        log = calm(ws[n])
        n == "gc" and os.utime(log)  # git gc writes the file again though nobody was there
    write(ws["dirty"] / "u"), git(r, "worktree", "lock", "--reason", "mine", ws["locked"])
    write(ws["merged"] / "target/x")
    old = answer(p, "remove", worktree(r, "old"))["removed"]
    age(old, 20)
    with started() as start:
        pid = start(":", ws["busy"])
        before, seen = snapshot(p), listed(p)
        doc = answer(p, "clean")
        same({k for k, v in snapshot(p).items() if before.get(k) != v}, set(), "without --yes nothing changes")
        same((set(doc), doc["removed"], doc["purged"]), ({"finished", "kept", "removed", "purged"}, [], []))
        gone = {"merged", "squashed", "gc", "far"}
        same({w["name"] for w in doc["finished"]}, gone)
        same({w["name"]: set(kinds(w)) for w in doc["kept"]}, {"recent": {"recent"}, "dirty": {"untracked"}, "busy": {"busy"}, "locked": {"locked"}})
        same([w for w in doc["finished"]], [seen[w["path"]] for w in doc["finished"]], "the same facts as in the list")
        text = phorest(p, "clean").stdout.decode()
        assert all(n in text for n in gone | {"recent", "dirty", "busy", "locked", str(pid), "--yes"}), text
        done = answer(p, "clean", "--yes")
        same({w["name"] for w in done["finished"]}, gone)
        same({t["path"] for t in done["removed"]}, {str(ws[n]) for n in gone})
        same([t["id"] for t in done["purged"]], [old["id"]])
        same(set(listed(p)), {str(w) for n, w in ws.items() if n not in gone})
    for t in done["removed"]:
        same(answer(p, "restore", t["id"])["path"], t["path"])
    got = listed(p)
    same({n: got[str(ws[n])]["state"] for n in gone}, {"merged": "merged", "squashed": "squashed", "gc": "merged", "far": "merged"}, "still finished after a restore")
    same(answer(place("clean_none"), "clean", "--yes"), {"finished": [], "kept": [], "removed": [], "purged": []})


# Nothing lost, whatever comes after what


KINDS = ("changed", "staged", "untracked", "ignored", "hidden", "cache", "commit")


def sequence(seed):
    rng = random.Random(seed)
    p = place(f"nothing_lost-{seed}")
    r = repo(p / "r")
    live, held, gone, story, serial = {}, {}, [], [], iter(range(10_000))

    class Model:
        def __init__(self, name):
            self.name, self.w = name, worktree(r, name)
            self.kinds, self.commits, self.open, self.own, self.calm = set(), [git(self.w, "rev-parse", "HEAD")], False, False, False

        def change(self, kind):
            f = self.w / f"{self.name}-{next(serial)}"
            if kind == "commit":
                self.commits.append(commit(self.w, f.name))
                self.open, self.own, self.calm = True, True, False
                self.kinds -= {"staged"}
                return
            if kind == "changed":
                write(self.w / "a.txt", f"edit {next(serial)}\n")
            elif kind == "staged":
                write(f), git(self.w, "add", f.name)
            elif kind == "untracked":
                write(f.parent / "loose" / f.name) if rng.random() < 0.5 else write(f)
            elif kind == "ignored":
                write(self.w / "logs" / f.name)
            elif kind == "hidden":
                git(self.w, "update-index", "--skip-worktree", "b.txt"), write(self.w / "b.txt", f"hidden {next(serial)}\n")
            elif kind == "cache":
                return write(self.w / "target" / f.name)
            self.kinds.add(kind)

        def blockers(self):
            return {"changed" if k == "staged" else k for k in self.kinds} | ({"commits"} if self.open else set())

        def seen(self):
            self.files = files(self.w)

    def verify(what):
        same(set(listed(p)), {str(m.w) for m in live.values()}, what)
        same({t["id"] for t in trash(p)}, set(held), what)
        for m in live.values():
            same(files(m.w), m.files, f"{what}: {m.name} in its place")
        for id, m in held.items():
            same(files(r / ".git/worktree-trash" / id), m.files, f"{what}: {m.name} in the trash")
        all = [c for m in [*live.values(), *held.values()] for c in m.commits]
        assert not run_git_fails(r, "rev-list", "--no-walk", *all, "HEAD"), f"{what}: a commit is lost"

    def to_trash(t):
        m = next(m for m in live.values() if str(m.w) == t["path"])
        held[t["id"]] = live.pop(m.name)
        m.calm = False

    def restore(id):
        same(answer(p, "restore", id)["path"], str(held[id].w))
        m = held.pop(id)
        live[m.name] = m

    for i in range(rng.randint(2, 3)):
        live[f"w{i}"] = Model(f"w{i}")
    try:
        for _ in range(7):
            for m in live.values():
                for kind in rng.sample(KINDS, rng.choice([0, 0, 1, 2, 4])):
                    m.change(kind), story.append(f"{m.name} {kind}")
                if rng.random() < 0.4:
                    git(r, "merge", "-q", "--no-edit", "--no-ff", m.name), story.append(f"merge {m.name}")
                    m.open = False
                if rng.random() < 0.5:
                    calm(m.w)
                    m.calm = True
                m.seen()
            step = rng.choice(["remove", "remove", "force", "force", "clean", "restore", "restore", "attack", "purge"])
            m = rng.choice(list(live.values())) if live else None
            story.append(f"{step} {m and m.name}")
            if step == "remove" and m:
                doc = answer(p, "remove", m.name, code=1 if m.blockers() else 0)
                same(set(kinds(doc)) if m.blockers() else set(), m.blockers())
                m.blockers() or to_trash(doc["removed"])
            elif step == "force" and m:
                doc = answer(p, "remove", m.name, "--force")
                same({b["kind"] for b in doc["forced"]}, m.blockers())
                to_trash(doc["removed"])
            elif step == "clean":
                want = {str(m.w) for m in live.values() if m.own and m.calm and not m.blockers()}
                doc = answer(p, "clean", "--yes")
                same({t["path"] for t in doc["removed"]}, want)
                [to_trash(t) for t in doc["removed"]]
            elif step == "restore" and held:
                restore(rng.choice(list(held)))
            elif step == "attack":
                attack(r)
            elif step == "purge" and held and rng.random() < 0.5:
                same({t["id"] for t in answer(p, "trash", "--purge", "--days", "0")["purged"]}, set(held), "what goes is named")
                gone += held.values()
                held.clear()
            verify(step)
        attack(r)
        for id in list(held):
            restore(id)
        verify("all restored")
    except Exception as e:
        raise AssertionError(f"SEED={seed}, after {', '.join(story)}: {e}") from e
    shutil.rmtree(p)


@check("rule", "after any random run of commands each file and commit is in place, in the trash and restorable, or was named")
def nothing_lost():
    """make test ONLY=nothing_lost SEED=7 SEQUENCES=200 runs other ones, and SEQUENCES=1 with a seed from a failure that one."""
    from concurrent.futures import ThreadPoolExecutor

    first, n = int(os.environ.get("SEED", time.time())), int(os.environ.get("SEQUENCES", 25))
    print(f"     nothing_lost: SEED={first} SEQUENCES={n}", flush=True)
    repo(place("nothing_lost") / "r")  # makes the template that the two threads copy
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(sequence, range(first, first + n)))


# What a person sees


@check("published", "what remove, clean, trash and restore draw has the colours of the look, and none in a pipe")
def look_effects():
    from look import AMBER, DEEP, FRAME, GREEN, NEON, RED

    p = place("look_effects")
    r = repo(p / "r")
    done, busy = worktree(r, "done"), worktree(r, "dirty")
    commit(done, "x"), git(r, "merge", "-q", "--no-ff", "--no-edit", "done"), calm(done)
    write(busy / "red\x1b[31m\nname"), write(busy / ".env")
    text = lambda lines, colour: " ".join("".join(c[0] for c in l if c[1] == colour).strip() for l in lines)
    ph = {"PH_PANE": "x"}

    def drawn(*args):
        out = on_terminal(p, *args, env=ph, columns=110)
        lines = cells(out)
        assert {c[1] for l in lines for c in l if c[0] and c[0] in FRAME} <= {NEON}, args
        assert {c[2] for l in lines for c in l} <= {None, DEEP}, args
        assert all(len(l) <= 110 for l in lines), args
        return lines

    refused = drawn("remove", "dirty")
    assert "phorest:" in text(refused, RED) and "untracked" in text(refused, AMBER), refused
    assert "done" in text(drawn("clean"), NEON) and "merged" in text(drawn("clean"), GREEN)
    out = drawn("remove", "dirty", "--force")
    id = trash(p)[0]["id"]
    assert id in text(out, NEON), "the id is what one acts on"
    assert id in text(drawn("trash"), NEON)
    assert "dirty" in text(drawn("restore", id), NEON), "what one can go to again"
    for args in (["remove", "dirty"], ["clean"], ["remove", "dirty", "--force"], ["trash"], ["trash", "--purge", "--days", "0"], ["clean", "--yes"], ["restore", "x"]):
        piped = phorest(p, *args, env=ph)
        assert piped.stdout + piped.stderr and b"\x1b" not in piped.stdout + piped.stderr, args
