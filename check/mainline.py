"""Phase 3: update, new and land, against a twin where plain git does the same.

Somebody else really pushes to a bare repository that both twins call origin. Then phorest runs in one and git in the other.
"""

import fcntl
import hashlib
import json
import os
import pty
import re
import shutil
import signal
import subprocess
import termios
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import lib
from effects import Cut, back, purged, trash, whole
from facts import snapshot, started
from lib import answer, check, commit, executable, git, kinds, listed, on_terminal, place, repo, same, worktree, write, phorest

NEVER = "--ff-only", "--no-overwrite-ignore", "--no-autostash"


def moved(src, dst):
    """A copy of a whole place that knows its own paths. The commits are the same, so twins can be compared by hash."""
    shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
    for f in [*dst.rglob(".git"), *dst.rglob("gitdir"), *dst.rglob("config")]:
        if f.is_file() and str(src) in f.read_text():
            f.write_text(f.read_text().replace(str(src), str(dst)))
    return dst


def cloned(name):
    """A place with r, a clone of origin.git with one commit on main."""
    template = lib.TMP / "template-cloned"
    if not template.exists():
        git(lib.TMP, "clone", "-q", "--bare", repo(template / "seed"), template / "origin.git")
        shutil.rmtree(template / "seed")
        git(template, "clone", "-q", template / "origin.git", template / "r")
    return moved(template, place(name))


def push(p, files, branch="main"):
    """Somebody else pushes one commit to origin."""
    other = lib.TMP / "somebody" / f"{p.name}-{time.time_ns()}"
    other.parent.mkdir(exist_ok=True)
    git(p, "clone", "-q", p / "origin.git", other)
    if branch != "main":
        git(other, "switch", "-qc", branch)
    for name, text in files.items():
        write(other / name, text)
        git(other, "add", "-f", "--", name)
    git(other, "commit", "-qm", "from somebody else")
    git(other, "push", "-q", "origin", branch)
    return git(other, "rev-parse", "HEAD")


def files(d):
    """Every file and folder below d by content and mode, without the git folder."""
    out = {}
    for base, dirs, names in os.walk(d):
        dirs[:] = [x for x in dirs if x != ".git"]
        for x in [*dirs, *(n for n in names if n != ".git")]:
            f = Path(base) / x
            what = os.readlink(f) if f.is_symlink() else "" if f.is_dir() else hashlib.sha256(f.read_bytes()).hexdigest()
            out[str(f.relative_to(d))] = (what, f.lstat().st_mode)
    return out


def state(p, remotes=True):
    """All that a person would call the state of the repository r in p: refs, and files, index and status of each worktree."""
    r = p / "r"
    trees = [l[9:] for l in git(r, "worktree", "list", "--porcelain").split("\n") if l.startswith("worktree ")]
    out = {"list": git(r, "worktree", "list", "--porcelain").replace(str(p), ""), "files": files(r)}
    out["refs"] = git(r, "for-each-ref", *(() if remotes else ("refs/heads", "refs/tags", "refs/stash")))
    out["config"] = (r / ".git/config").read_text().replace(str(p), "")
    out["exclude"] = (r / ".git/info/exclude").read_text() if (r / ".git/info/exclude").exists() else None
    for t in filter(os.path.isdir, trees):
        out[t.replace(str(p), "")] = (files(t), git(t, "ls-files", "-s", "-v"), git(t, "status", "--porcelain", "--ignored"))
    return out


def differ(a, b):
    return {k: (a.get(k), b.get(k)) for k in a.keys() | b.keys() if a.get(k) != b.get(k)}


def update(p, code=0, **kw):
    """The answer of phorest update about r."""
    doc = answer(p, "update", code=code, **kw)
    same("error" in doc, bool(code))
    one = [x for x in doc["repos"] if x["repo"] == str(p / "r")]
    same((len(one), list(one[0])), (1, ["repo", "main", "result", "detail"]))
    return one[0]


# The real event


@check("live", "somebody pushes, and update leaves refs, files, index and status as plain git does, wherever main is checked out")
def update_event():
    for at in ("main checkout", "linked worktree", "nowhere"):
        p = cloned(f"update_event_{at.split()[0]}")
        r = p / "r"
        if at != "main checkout":
            git(r, "switch", "-qc", "other")
        main = {"main checkout": r, "linked worktree": r / ".github/worktrees/m"}.get(at)
        if at == "linked worktree":
            git(r, "worktree", "add", "-q", ".github/worktrees/m", "main")
        feat = worktree(r, "feat")
        commit(feat, "own"), write(feat / "a.txt", "edited\n")
        for d in {r, main} - {None}:  # work that is not in the way
            write(d / "b.txt", "edited\n"), write(d / "loose"), write(d / ".env"), write(d / "staged"), git(d, "add", "staged")
        q = moved(p, place(f"{p.name}_twin"))
        tip = push(p, {"a.txt": "theirs\n", "new/file": "theirs\n"})
        shutil.rmtree(q / "origin.git"), shutil.copytree(p / "origin.git", q / "origin.git")
        same(update(p), {"repo": str(r), "main": "main", "result": "updated", "detail": "1 commit"}, at)
        if main:
            there = q / main.relative_to(p)
            git(there, "fetch", "-q", "origin"), git(there, "merge", "-q", "--ff-only", "origin/main")
        else:
            git(q / "r", "fetch", "-q", "origin", "main:main")
        same(differ(state(p), state(q)), {}, at)
        same(git(r, "rev-parse", "main"), tip)
        same(git(r, "reflog", "main", "--format=%H"), git(q / "r", "reflog", "main", "--format=%H"))
        before = state(p)
        same(update(p)["result"], "current")
        same(differ(state(p), before), {}, "a second time changes nothing")


# What main is, and where


@check("live", "ahead, diverged, no remote and unreachable are told apart, and main stays where plain git leaves it")
def update_states():
    for name, code in {"ahead": 0, "diverged": 1, "no-remote": 0, "unreachable": 1}.items():
        p = cloned(f"update_{name}")
        r = p / "r"
        if name in ("ahead", "diverged"):
            commit(r, "own")
        if name != "ahead":
            push(p, {"theirs": "x\n"})
        if name == "no-remote":
            git(r, "remote", "remove", "origin")
        if name == "unreachable":
            shutil.move(p / "origin.git", p / "away")
        before = state(p, remotes=False)
        got = update(p, code)
        same((got["main"], got["result"]), ("main", name))
        same(differ(state(p, remotes=False), before), {}, name)
        git(r, "switch", "-qc", "other")
        plain = lib.run(["git", "fetch", "origin", "main:main"], r)
        same(plain.returncode == 0, False, name)
        same(git(r, "rev-parse", "main"), before["refs"].split()[0], "git does not move it either")
    assert "1 commit" in update(lib.TMP / "update_diverged", 1)["detail"]
    # What an earlier fetch brought is used even when origin is away now, and the answer still says that it is.
    p = cloned("update_last_known")
    tip = push(p, {"theirs": "x\n"})
    git(p / "r", "fetch", "-q", "origin"), shutil.move(p / "origin.git", p / "away")
    same(update(p, 1)["result"], "unreachable")
    same((git(p / "r", "rev-parse", "HEAD"), git(p / "r", "status", "--porcelain")), (tip, ""))


def refused(p, word, code=1):
    """update says blocked with this word, and nothing but origin's refs changed."""
    before = state(p, remotes=False)
    got = update(p, code)
    same(got["result"], "blocked", got)
    assert word in got["detail"], got
    same(differ(state(p, remotes=False), before), {}, word)


@check("live", "a file in the way of the update stops it, tracked, untracked or ignored, and git itself stops there too")
def update_in_the_way():
    cases = {
        "edited": ("a.txt", "a.txt"), "staged": ("a.txt", "a.txt"), "untracked": ("new", "new"), "ignored": (".env", ".env"),
        "ignored folder": ("logs/run.txt", "logs"), "ignored cache": ("target/x", "target"), "autostash": ("a.txt", "a.txt"),
    }
    for name, (mine, theirs) in cases.items():
        p = cloned(f"way_{name.replace(' ', '_')}")
        r = p / "r"
        write(r / mine, "MINE\n")
        if name == "staged":
            git(r, "add", mine)
        if name == "autostash":
            git(r, "config", "merge.autoStash", "true")
        push(p, {theirs: "theirs\n"})
        refused(p, theirs)
        same((r / mine).read_text(), "MINE\n", name)
        assert lib.run(["git", "merge", *NEVER, "origin/main"], r).returncode, f"{name}: git would have gone on"


@check("live", "main held by a rebase, a bisect or an am, in a folder that is gone, or in two places at once is not moved")
def update_held():
    def ahead(p, *steps):
        """main has commits that origin has too, so that only the operation can stop the update."""
        for n in steps:
            commit(p / "r", n)
        git(p / "r", "push", "-q", "origin", "main")

    for name, word in {"rebase": "rebase", "bisect": "bisect", "am": "am", "update-refs": "checked out", "gone": "missing", "twice": "two"}.items():
        p = cloned(f"held_{name}")
        r = p / "r"
        ahead(p, "1", "2")
        if name == "rebase":
            git(r, "rebase", "-q", "-f", "--exec", "false", "HEAD~1", ok=False)
        elif name == "bisect":
            git(r, "bisect", "start", "HEAD", "HEAD~2")
        elif name == "am":
            write(p / "patch", "From 0 Mon Sep 17 00:00:00 2001\nFrom: t <t@t>\nDate: Thu, 1 Jan 2026 00:00:00 +0000\nSubject: x\n\n---\ndiff --git a/none b/none\n--- a/none\n+++ b/none\n@@ -1 +1 @@\n-a\n+b\n-- \n")
            git(r, "am", p / "patch", ok=False)
        elif name == "update-refs":
            git(r, "switch", "-qc", "top"), commit(r, "3")
            git(r, "rebase", "-q", "-f", "--update-refs", "--exec", "false", "HEAD~2", ok=False)
        else:
            git(r, "switch", "-qc", "other"), git(r, "worktree", "add", "-q", p / "m", "main")
            if name == "gone":
                shutil.rmtree(p / "m")
            else:
                git(r, "switch", "-q", "--ignore-other-worktrees", "main")
        push(p, {"theirs": "x\n"})
        refused(p, word)


@check("live", "a lock that another git left behind stops the update before any file changes")
def update_locked():
    for lock in ("index.lock", "HEAD.lock", "refs/heads/main.lock"):
        p = cloned(f"locked_{lock.replace('/', '_')}")
        push(p, {"theirs": "x\n", "a.txt": "theirs\n"})
        write(p / "r/.git" / lock, "")
        refused(p, "lock")
        assert (p / "r/.git" / lock).exists(), "it may belong to a git that is running"
        (p / "r/.git" / lock).unlink()
        same(update(p)["result"], "updated", lock)


@check("rule", "without a local main nothing is made up, and settings that let a fetch write into local branches are not used")
def update_odd():
    p = cloned("odd_no_local")
    git(p / "r", "switch", "-qc", "other"), git(p / "r", "branch", "-qD", "main")
    push(p, {"theirs": "x\n"})
    before = state(p, remotes=False)
    same(update(p)["result"], "current")
    same(differ(state(p, remotes=False), before), {})
    p = cloned("odd_mirror")
    git(p / "r", "switch", "-qc", "other"), commit(p / "r", "own")
    push(p, {"theirs": "x\n"}, "other")
    git(p / "r", "config", "remote.origin.fetch", "+refs/heads/*:refs/heads/*")
    refused(p, "remote.origin.fetch")
    # Neither main nor master, and no commit at all.
    p = place("odd_no_main")
    repo(p / "r", "trunk")
    same((update(p)["main"], update(p)["result"]), (None, "no-remote"))
    q = place("odd_empty")
    git(q, "init", "-q", "r")
    same((update(q)["main"], update(q)["result"]), (None, "no-remote"))


@check("live", "every repository is updated, --repo takes one, and one that fails does not stop the others")
def update_all():
    p = place("update_all")
    tips = {}
    for n in ("a", "b", "c", "d"):
        sub = moved(cloned(f"update_all_{n}"), p / n)
        if n != "d":
            tips[n] = push(sub, {n: "x\n"})
    commit(p / "c/r", "own")
    worktree(p / "b/r", "w")
    doc = answer(p, "update", "--repo", p / "b/r/.github/worktrees/w")
    same([(x["repo"], x["result"]) for x in doc["repos"]], [(str(p / "b/r"), "updated")])
    doc = answer(p, "update", code=1)
    same({x["repo"]: x["result"] for x in doc["repos"]}, {str(p / f"{n}/r"): s for n, s in {"a": "updated", "b": "current", "c": "diverged", "d": "current"}.items()})
    same({n: git(p / n / "r", "rev-parse", "main") for n in ("a", "b")}, {n: tips[n] for n in ("a", "b")})
    same(answer(place("update_none"), "update"), {"repos": []})
    answer(p, "update", "x", code=2), answer(p, "update", "--all", code=2), answer(p, "update", "--repo", lib.TMP, code=1)


# What the owner has set


def fake_ssh(path, log):
    """An ssh that notes its arguments and runs the command here instead of on the host."""
    executable(path, f'#!/bin/sh\n[ "$1" = -G ] && exit 1\necho "$0 $*" >> "{log}"\nfor last; do :; done\nexec /bin/sh -c "$last"\n')


@check("published", "ssh may not ask for a password, unless the owner set an ssh command: that one runs as he wrote it")
def update_ssh():
    # git-config(1), core.sshCommand, and git(1), GIT_SSH_COMMAND and GIT_SSH: which one counts. ssh_config(5): BatchMode.
    p = cloned("update_ssh")
    r = p / "r"
    log = p / "log"
    for n in ("ssh", "his", "hers", "third"):
        fake_ssh(p / "bin" / n, log)
    git(r, "remote", "set-url", "origin", f"ssh://somewhere{p}/origin.git")
    path = {"PATH": f"{p}/bin:{lib.ENV['PATH']}"}
    for setting, env, want in (
        (None, {}, "bin/ssh -o BatchMode=yes "),
        (None, {"GIT_SSH": str(p / "bin/third")}, "bin/third "),
        (None, {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.sshCommand", "GIT_CONFIG_VALUE_0": f"{p}/bin/his -z"}, "bin/his -z "),
        (f"{p}/bin/his -x", {}, "bin/his -x "),
        (f"{p}/bin/his -x", {"GIT_SSH_COMMAND": f"{p}/bin/hers -y"}, "bin/hers -y "),
    ):
        if setting:
            git(r, "config", "core.sshCommand", setting)
        tip = push(p, {"theirs": f"{want}\n"})
        same(update(p, env={**path, **env})["result"], "updated", want)
        same(git(r, "rev-parse", "main"), tip)
        line = log.read_text().splitlines()[-1]
        assert want in line and ("BatchMode" in line) == ("BatchMode" in want), line


@check("live", "a filter that writes files, like git lfs, works in an update as it does in plain git")
def update_filter():
    p = cloned("update_filter")
    r = p / "r"
    # The settings of git lfs, with sed in its place.
    for k, v in {"clean": "sed s/real/pointer/", "smudge": "sed s/pointer/real/", "required": "true"}.items():
        git(r, "config", f"filter.lfs.{k}", v)
    q = moved(p, place("update_filter_twin"))
    push(p, {".gitattributes": "*.bin filter=lfs\n", "x.bin": "pointer\n"})
    same(update(p)["result"], "updated")
    git(q / "r", "remote", "set-url", "origin", p / "origin.git"), git(q / "r", "pull", "-q", "--ff-only")
    same((r / "x.bin").read_text(), "real\n")
    same(files(r), files(q / "r"))
    same(git(r, "status", "--porcelain"), "")


@check("live", "a tag or a branch of origin that only this repository still has survives update and new, whatever the settings prune")
def update_prunes_nothing():
    p = cloned("prunes_nothing")
    r = p / "r"
    push(p, {"x": "x\n"}, "old"), git(r, "fetch", "-q", "origin"), git(p / "origin.git", "branch", "-qD", "old")
    git(r, "switch", "-q", "--detach"), commit(r, "own"), git(r, "tag", "light"), commit(r, "own2"), git(r, "tag", "-a", "-m", "x", "full")
    git(r, "switch", "-q", "main")
    for key in ("fetch.prune", "fetch.pruneTags", "remote.origin.prune", "remote.origin.pruneTags"):
        git(r, "config", key, "true")
    q = moved(p, place("prunes_nothing_twin"))
    held = lambda d: git(d, "for-each-ref", "refs/tags", "refs/remotes/origin/old")
    before = held(r)
    same(len(before.split("\n")), 3)
    push(p, {"one": "x\n"})
    same(update(p)["result"], "updated")
    same(held(r), before, "update")
    push(p, {"two": "x\n"})
    same(answer(p, "new", "w", cwd=r)["update"], "updated")
    same(held(r), before, "new")
    git(r, "switch", "-qc", "other")
    push(p, {"three": "x\n"})
    same(update(p)["result"], "updated")
    same(held(r), before, "update, with main checked out nowhere")
    git(q / "r", "fetch", "-q", "origin")
    same(held(q / "r"), "", "plain git deletes all three")


def alive(pid):
    return subprocess.run(["/bin/ps", "-p", str(pid)], capture_output=True).returncode == 0


@check("rule", "a remote that hangs is given up after 30 seconds, one that a person stops at once, and nothing stays running")
def update_hangs():
    p = place("update_hangs")
    slow, quick = moved(cloned("hangs_slow"), p / "slow"), moved(cloned("hangs_quick"), p / "quick")
    push(quick, {"theirs": "x\n"})
    # The shell waits for a child of its own, so stopping git alone would leave two programs behind.
    executable(p / "ssh", f'#!/bin/sh\n[ "$1" = -G ] && exit 1\n/bin/sleep 300 &\necho $$ $! > "{p}/pids.new"\nmv "{p}/pids.new" "{p}/pids"\nwait\n')
    git(slow / "r", "remote", "set-url", "origin", "ssh://nowhere.invalid/x"), git(slow / "r", "config", "core.sshCommand", p / "ssh")
    before = state(slow)
    pids = lambda: [int(x) for x in (p / "pids").read_text().split()]
    try:
        start = time.time()
        doc = answer(p, "update", code=1)
        took = time.time() - start
        got = {x["repo"]: x for x in doc["repos"]}
        same((got[str(quick / "r")]["result"], got[str(slow / "r")]["result"]), ("updated", "unreachable"))
        assert "30 seconds" in got[str(slow / "r")]["detail"], got
        assert 29 < took < 60, took
        same([alive(x) for x in pids()], [False, False])
        same(differ(state(slow), before), {})
        (p / "pids").unlink()
        w = subprocess.Popen([lib.PHOREST, "update", "--repo", slow / "r"], cwd=p, env={**lib.ENV, "PHOREST_ROOT": str(p)}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        while not (p / "pids").exists():
            assert w.poll() is None and time.time() - start < 120
            time.sleep(0.1)
        w.send_signal(signal.SIGINT)
        w.communicate(timeout=20)
        same(w.returncode, 1)
        same([alive(x) for x in pids()], [False, False])
    finally:
        for x in pids() if (p / "pids").exists() else []:
            if alive(x):
                os.kill(x, signal.SIGKILL)


@check("rule", "the text of update names each repository and what happened, amber for what blocks, red only for an error")
def update_text():
    p = place("update_text")
    a, b, c = (moved(cloned(f"update_text_{n}"), p / n) for n in "abc")
    push(a, {"theirs": "x\n"}), push(b, {"a.txt": "theirs\n"}), write(b / "r/a.txt", "mine\n"), shutil.rmtree(c / "origin.git")
    lines = lib.cells(on_terminal(p, "update"))
    widths = {len(l) for l in lines[:-1]}
    assert len(widths) == 1 and max(widths) <= 100, widths
    colour = lambda word: {c[1] for l in lines for i in range(len(l)) if "".join(x[0] or "\0" for x in l[i : i + len(word)]) == word for c in l[i : i + len(word)]}
    same((colour("updated"), colour("blocked"), colour("unreachable")), ({None}, {(251, 183, 41)}, {(255, 92, 92)}))
    out = phorest(p, "update")
    same(out.returncode, 1)
    text = out.stdout.decode()
    assert b"\x1b" not in out.stdout + out.stderr and all(str(p / n / "r") in text for n in "abc") and "a.txt" in text, text


# New


def new(p, name, code=0, cwd=None, **kw):
    doc = answer(p, "new", name, code=code, cwd=cwd or p / "r", **kw)
    if not code:
        same(list(doc), ["path", "branch", "update"])
    return doc


@check("live", "somebody pushes, and new starts the branch from that commit, exactly as plain git does")
def new_event():
    p = cloned("new_event")
    r = p / "r"
    other = worktree(r, "other")
    write(r / "sub/deep/file"), write(r / "b.txt", "edited\n")
    q = moved(p, place("new_event_twin"))
    tip = push(p, {"theirs": "x\n"})
    shutil.rmtree(q / "origin.git"), shutil.copytree(p / "origin.git", q / "origin.git")
    # From the main checkout, a subfolder, a linked worktree, and from outside with --repo.
    for name, cwd, args in (("plain", r, ()), ("fix/login", r / "sub/deep", ()), ("from-linked", other, ()), ("named", p, ("--repo", other))):
        path = r / ".github/worktrees" / name
        same(answer(p, "new", name, *args, cwd=cwd), {"path": str(path), "branch": name, "update": "updated" if name == "plain" else "current"})
        same(git(path, "rev-parse", "HEAD"), tip)
        if name == "plain":
            git(q / "r", "pull", "-q", "--ff-only")
        git(q / "r", "worktree", "add", "-q", "--no-track", "-b", name, f".github/worktrees/{name}", "main")
    same(differ(state(p), state(q)), {})
    for name in ("plain", "fix/login"):
        log = "refs/heads/" + name, "--format=%gs"
        assert git(r, "reflog", *log).startswith("branch: Created from"), "the list needs it to tell new from merged"
    same({w["state"] for w in lib.listed(p).values()}, {"new"})
    same(answer(p, "go", "fix/login")["path"], str(r / ".github/worktrees/fix/login"))
    same(answer(p, "diff", "fix/login"), {"base": tip, "commits": [], "files": []})


def nothing_left(p, name, word="", **kw):
    """new refuses, and nothing but origin's refs is another than before."""
    before = state(p, remotes=False)
    doc = new(p, name, 1, **kw)
    assert word in doc["error"], doc
    same(differ(state(p, remotes=False), before), {}, name)
    return doc


@check("live", "new refuses a name that is taken here, on origin or on disk, and leaves nothing behind")
def new_taken():
    p = cloned("new_taken")
    r = p / "r"
    git(r, "branch", "here"), git(r, "branch", "fix/z"), git(r, "branch", "Mixed"), git(r, "pack-refs", "--all")
    push(p, {"x": "x\n"}, "there"), push(p, {"theirs": "x\n"})  # nobody here has fetched either of them
    main = git(r, "rev-parse", "main")
    nothing_left(p, "there", "origin")
    same(git(r, "rev-parse", "main"), main)
    for name in ("here", "main", "mixed", "fix", "fix/z/deeper"):
        nothing_left(p, name)
    wt = r / ".github/worktrees"
    write(wt / "file"), (wt / "empty").mkdir(), write(wt / "full/x"), (wt / "link").symlink_to("nowhere")
    for name in ("file", "empty", "full", "link", "file/below"):
        nothing_left(p, name)
    worktree(r, "gone", "-b", "another"), shutil.rmtree(wt / "gone")
    nothing_left(p, "gone", "git worktree prune")
    assert lib.run(["git", "worktree", "add", "-b", "gone", wt / "gone"], r).returncode, "plain git refuses it too"
    git(r, "branch", "-qD", "gone", ok=False)
    worktree(r, "outer", "-b", "third")
    nothing_left(p, "outer/inner", "inside")


@check("live", "new refuses what git does not take as a branch name, and says so")
def new_names():
    p = cloned("new_names")
    for name in ("", "a b", "a..b", "-x", "--", "@", "HEAD", "a/", "/a", "a//b", ".a", "a/.b", "x.lock", "a~1", "a^", "a:b", "@{-1}", "a\nb", "../out"):
        before = state(p)
        r = phorest(p, "new", "--json", "--", name, cwd=p / "r")
        same((r.returncode, r.stdout.count(b"\n")), (1, 1), name)
        same(differ(state(p), before), {}, name)
        if name != "@":  # git makes a branch of that name, but everywhere else it reads @ as HEAD
            assert lib.run(["git", "branch", "--", name], p / "r").returncode, f"git takes {name!r}"
    for args in (["new"], ["new", "a", "b"], ["new", "a", "--force"]):
        answer(p, *args, code=2, cwd=p / "r")
    answer(place("new_nowhere"), "new", "x", code=1)


@check("live", "new stops when main diverged, is blocked or has no commit, and leaves nothing behind")
def new_stops():
    p = cloned("new_diverged")
    commit(p / "r", "own"), push(p, {"theirs": "x\n"})
    same(nothing_left(p, "x", "diverged")["update"], "diverged")
    shutil.move(p / "origin.git", p / "away")
    same(nothing_left(p, "x", "diverged")["update"], "diverged")  # also when origin cannot be asked any more
    p = cloned("new_blocked")
    write(p / "r/a.txt", "mine\n"), push(p, {"a.txt": "theirs\n"})
    same(nothing_left(p, "x", "a.txt")["update"], "blocked")
    p = place("new_empty")
    git(p, "init", "-q", "r")
    nothing_left(p, "x", "commit")
    p = place("new_bare")
    git(p, "clone", "-q", "--bare", repo(p / "seed"), p / "b.git")
    assert "error" in answer(p, "new", "x", code=1, cwd=p / "b.git")
    assert not (p / "b.git/.github").exists()


@check("rule", "new goes on without origin from the last known main, and says that it did")
def new_offline():
    p = cloned("new_offline")
    r = p / "r"
    tip = push(p, {"theirs": "x\n"})
    git(r, "fetch", "-q", "origin"), shutil.move(p / "origin.git", p / "away")
    same(new(p, "x")["update"], "unreachable")
    same(git(r / ".github/worktrees/x", "rev-parse", "HEAD"), tip)
    out = phorest(p, "new", "y", cwd=r)
    same((out.returncode, out.stdout.decode()), (0, f"{r}/.github/worktrees/y\n"))
    assert b"last known" in out.stderr, out.stderr
    git(r, "remote", "remove", "origin")
    same(new(p, "z")["update"], "no-remote")
    git(r, "worktree", "add", "-q", p / "o", "-b", "o")
    # Without a local main the one of origin is the start, and no local one is made up.
    p = cloned("new_no_local")
    git(p / "r", "switch", "-qc", "other"), git(p / "r", "branch", "-qD", "main")
    tip = push(p, {"theirs": "x\n"})
    same(new(p, "x")["update"], "current")
    same(git(p / "r/.github/worktrees/x", "rev-parse", "HEAD"), tip)
    same(git(p / "r", "for-each-ref", "--format=%(refname)", "refs/heads"), "refs/heads/other\nrefs/heads/x")
    same(git(p / "r", "config", "--get-regexp", "^branch\\.x", ok=False), "", "it does not follow origin's main")


@check("live", "a post-checkout hook that fails leaves a whole worktree, a filter that fails leaves nothing, as in plain git")
def new_hook():
    p = cloned("new_hook")
    r = p / "r"
    hook = r / ".git/hooks/post-checkout"
    executable(hook, '#!/bin/sh\necho "hook says no" >&2\ntouch "$PWD/hook-ran"\nexit 3\n')
    q = moved(p, place("new_hook_twin"))
    out = phorest(p, "new", "x", "--json", cwd=r)
    same(out.returncode, 0)
    assert b"hook says no" in out.stderr, out.stderr
    assert lib.run(["git", "worktree", "add", "--no-track", "-b", "x", ".github/worktrees/x", "main"], q / "r").returncode
    same(differ(state(p, remotes=False), state(q, remotes=False)), {})
    assert (r / ".github/worktrees/x/hook-ran").exists()
    p = cloned("new_filter")
    r = p / "r"
    commit(r, ".gitattributes", "s filter=bad\n"), commit(r, "s")
    git(r, "config", "filter.bad.smudge", "false"), git(r, "config", "filter.bad.clean", "cat"), git(r, "config", "filter.bad.required", "true")
    nothing_left(p, "deep/er/x", "bad")
    same(git(r, "status", "--porcelain"), "")


@check("live", "after new the main checkout is clean, and the exclude line is written once and only if nothing ignores the folder")
def new_exclude():
    line = "/.github/worktrees/"
    for name, had, want in (("empty", "", f"{line}\n"), ("open", "*.swp", f"*.swp\n{line}\n"), ("none", None, f"{line}\n"),
                            ("covered", ".github/worktrees/\n", ".github/worktrees/\n"), ("folder", "/.github/worktrees/*/\n", "/.github/worktrees/*/\n")):
        p = cloned(f"exclude_{name}")
        r = p / "r"
        ignore = (r / ".gitignore").read_text().replace(".github/worktrees/\n", "")
        commit(r, ".gitignore", ignore)
        exclude = r / ".git/info/exclude"
        if had is None:
            shutil.rmtree(r / ".git/info")
        else:
            write(exclude, had)
        new(p, "one"), new(p, "a/two", cwd=r / ".github/worktrees/one")
        same(exclude.read_text(), want, name)
        same(git(r, "status", "--porcelain"), "", name)
    p = cloned("exclude_tracked")
    write(p / "r/.git/info/exclude", "")
    new(p, "one")
    same((p / "r/.git/info/exclude").read_text(), "", ".gitignore covers it")


@check("rule", "the text of new is the path, in the neon colour on a terminal")
def new_text():
    p = cloned("new_text")
    out = phorest(p, "new", "a", cwd=p / "r")
    same((out.returncode, out.stdout.decode()), (0, f"{p}/r/.github/worktrees/a\n"))
    assert b"\x1b" not in out.stderr
    lines = lib.cells(on_terminal(p, "new", "b", cwd=p / "r", env={"PH_PANE": "x"}))
    text = "".join(c[0] for c in lines[0])
    same((text, {c[1] for c in lines[0]}), (f"{p}/r/.github/worktrees/b", {(184, 44, 255)}))


# Landing


# With the same dates a merge commit of phorest and one of plain git are the same commit, down to its hash.
DATES = {f"GIT_{x}_DATE": "1700000000 +0000" for x in ("AUTHOR", "COMMITTER")}


def land(p, name="w", code=0, **kw):
    doc = answer(p, "land", name, code=code, env={**DATES, **kw.pop("env", {})}, **kw)
    if not code:
        same(set(doc), {"commit", "removed", "purged"})
    return doc


def twin_of(p):
    return moved(p, place(f"{p.name}_twin"))


def plain_land(q, branch="w", at=None, folder="w"):
    """What a person does with plain git, in the checkout of main."""
    r = q / "r"
    at = at or r
    if (q / "origin.git").exists() and git(r, "remote"):
        git(r, "fetch", "-q", "origin"), git(at, "merge", "-q", "--ff-only", "origin/main", ok=False)
    git(at, "merge", "-q", "--no-ff", "--no-edit", branch, env=DATES)
    git(r, "worktree", "remove", f".github/worktrees/{folder}"), git(r, "branch", "-qD", branch)
    return git(r, "rev-parse", "main")


def share_origin(p, q):
    shutil.rmtree(q / "origin.git"), shutil.copytree(p / "origin.git", q / "origin.git")


def merges(r):
    """The merge commits that main has."""
    return git(r, "rev-list", "--merges", "main").split()


def unchanged(p, before, what=""):
    same(differ(state(p, remotes=False), before), {}, what)


def real_work(p):
    """A worktree w on the branch feat/w with several commits of all kinds, and a main checkout that is in use."""
    r = p / "r"
    w = worktree(r, "w", "-b", "feat/w")
    commit(w, "sub/deep/new", "new\n"), commit(w, "a.txt", lib.LINES.replace("line 3\n", "line 3 by the branch\n"))
    executable(w / "run.sh", "#!/bin/sh\n"), (w / "link").symlink_to("a.txt"), (w / "bin").write_bytes(bytes(range(256)))
    git(w, "add", "."), git(w, "commit", "-qm", "a script, a link and bytes")
    write(w / "node_modules/x")
    commit(worktree(r, "stay"), "stay"), write(r / ".github/worktrees/stay/a.txt", "edited\n")
    write(r / "b.txt", "edited\n"), write(r / "loose"), write(r / ".env", "SECRET=1\n")
    return w


@check("live", "real work lands while somebody else pushes, and all is as after a plain pull, merge --no-ff and worktree remove")
def land_event():
    p = cloned("land_event")
    r = p / "r"
    w = real_work(p)
    want, q = whole(r, w), twin_of(p)
    theirs = push(p, {"theirs": "x\n", "a.txt": lib.LINES.replace("line 17\n", "line 17 by somebody else\n")})
    share_origin(p, q)
    tip, origin = git(w, "rev-parse", "HEAD"), git(p / "origin.git", "for-each-ref")
    doc = land(p)
    same(doc["commit"], git(r, "rev-parse", "main"))
    same(git(r, "log", "-1", "--format=%P|%an|%ae|%cn|%B", "main"), f"{theirs} {tip}|t|t@t|t|Merge branch 'feat/w'\n")
    same((doc["removed"]["path"], doc["removed"]["branch"], doc["removed"]["head"], doc["purged"]), (str(w), "feat/w", tip, []))
    same(git(p / "origin.git", "for-each-ref"), origin, "nothing is pushed")
    same(doc["commit"], plain_land(q, "feat/w"), "the very same commit as that of plain git")
    # It can come back, and then there is nothing more to merge.
    same(answer(p, "restore", doc["removed"]["id"]), {"path": str(w), "branch": "feat/w"})
    same({k: v for k, v in whole(r, w).items() if k.startswith("file ")}, {k: v for k, v in want.items() if k.startswith("file ")})
    same(land(p)["commit"], None)
    answer(p, "trash", "--purge", "--days", "0")
    same(differ(state(p), state(q)), {})
    same(git(r, "fsck", "--no-dangling"), "")


CHANGING = r"^lsof| fetch | merge-tree --write-tree --name-only | commit-tree | merge --ff-only | update-ref | worktree (?!list)"


def land_again(p, what):
    """The second run after a cut. It ends the job, unless the first one had come to its end and only not said so."""
    r = lib.run([lib.PHOREST, "land", "w", "--json"], p, {"PHOREST_ROOT": str(p), **DATES})
    if r.returncode:
        assert b"in the trash already" in r.stdout, f"{what}: {r.stdout.decode()}"
    held = trash(p)
    same([t["path"] for t in held], [str(p / "r/.github/worktrees/w")], what)
    return held[0]


@check("live", "a landing killed at any git call that changes something is ended by a second run, with one merge commit and no more")
def land_killed():
    base = cloned("land_killed")
    write(base / "r/b.txt", "edited\n")
    w = worktree(base / "r", "w")
    commit(w, "new"), commit(w, "a.txt", lib.LINES.replace("line 3\n", "mine\n"))
    push(base, {"theirs": "x\n"})
    q = twin_of(base)
    plain_land(q)
    want = state(q)
    p = moved(base, place("land_killed_0"))
    cut = Cut(p)
    cut.env |= DATES
    calls = cut(p, "land", "w")
    points = [(i + 1, when) for i, c in enumerate(calls) if re.search(CHANGING, c) for when in ("before", "after")] + [(len(calls), "after")]
    for word in ("fetch", "merge-tree --write-tree --name-only", "commit-tree", "merge --ff-only", "worktree lock", "update-ref -d"):
        assert any(word in calls[at - 1] for at, _ in points), f"{word} is not among {calls}"

    def one(point):
        at, when = point
        p = moved(base, place(f"land_killed_{at}_{when}"))
        cut = Cut(p)
        cut.env |= DATES
        what = f"killed {when} {calls[at - 1]!r}"
        cut(p, "land", "w", at=at, when=when)
        t = land_again(p, what)
        same(len(merges(p / "r")), 1, what)
        answer(p, "trash", "--purge", "--days", "0")
        assert purged(t), what
        same(differ(state(p), want), {}, what)
        shutil.rmtree(p)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(one, points))


def refused_land(p, *words, name="w", **kw):
    """land refuses, says these words, and nothing but origin's refs is another than before."""
    before = state(p, remotes=False)
    doc = land(p, name, 1, **kw)
    assert all(x in doc["error"] for x in words) and "commit" not in doc, doc
    unchanged(p, before, words)
    return doc


@check("live", "a file of ours in the main checkout that the landing would write stops it, and nothing has moved or changed")
def land_in_the_way():
    cases = {
        "untracked": ("new", "new"), "ignored": (".env", ".env"), "ignored folder": ("logs/run.txt", "logs"), "ignored file": ("logs", "logs/run.txt"),
        "edited": ("a.txt", "a.txt"), "staged": ("a.txt", "a.txt"), "autostash": ("a.txt", "a.txt"),
    }
    for name, (mine, theirs) in cases.items():
        p = cloned(f"land_way_{name.replace(' ', '_')}")
        r = p / "r"
        commit(worktree(r, "w"), theirs, "theirs\n")
        write(r / mine, "MINE\n")
        if name == "staged":
            git(r, "add", mine)
        if name == "autostash":
            git(r, "config", "merge.autoStash", "true")
        if name == "untracked":  # not even as far as origin
            push(p, {"theirs": "x\n"})
        refused_land(p, "blocked", min(mine, theirs, key=len))
        same((r / mine).read_text(), "MINE\n", name)
        if name == "ignored":  # why this is not left to git merge --no-ff
            git(r, "merge", "-q", "--no-ff", "--no-edit", "--no-overwrite-ignore", "w")
            same((r / mine).read_text(), "theirs\n")
    # What is only beside it stays as it is, staged too, where git merge --no-ff would refuse.
    p = cloned("land_beside")
    r = p / "r"
    commit(worktree(r, "w"), "logs/new"), write(r / "b.txt", "staged\n"), git(r, "add", "b.txt"), write(r / "b.txt", "edited\n"), write(r / "logs/mine"), write(r / "loose")
    land(p)
    same(git(r, "status", "--porcelain"), "MM b.txt\n?? loose")
    same((git(r, "show", ":b.txt"), (r / "b.txt").read_text(), (r / "logs/mine").exists()), ("staged", "edited\n", True))


@check("live", "a conflict is named before anything is touched: every file, index and ref is the same, also when origin is ahead")
def land_conflict():
    p = cloned("land_conflict")
    r = p / "r"
    w = worktree(r, "w")
    commit(w, "a.txt", "mine\n"), commit(w, "ü b", "mine\n"), commit(w, "fine")
    commit(r, "a.txt", "theirs\n"), commit(r, "ü b", "theirs\n")
    write(r / "b.txt", "edited\n"), write(r / ".env"), write(r / "loose")
    git(r, "push", "-q", "origin", "main"), git(r, "fetch", "-q", "origin")
    held = lambda: {k: v for k, v in snapshot(p).items() if "/objects" not in str(k) and os.path.isfile(k)}
    before = held()
    doc = land(p, code=1)
    assert "conflict" in doc["error"] and "a.txt" in doc["error"] and "ü b" in doc["error"] and "fine" not in doc["error"], doc
    after = held()
    same({k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}, set())
    assert lib.run(["git", "merge", "--no-ff", "--no-edit", "w"], twin_of(p) / "r").returncode, "git finds a conflict too"
    # The other side of it is only on origin.
    p = cloned("land_conflict_origin")
    commit(worktree(p / "r", "w"), "a.txt", "mine\n"), push(p, {"a.txt": "theirs\n"})
    refused_land(p, "conflict", "a.txt")


@check("live", "main in another worktree or checked out nowhere lands as plain git does it, and one that a rebase holds does not move")
def land_main_elsewhere():
    for at in ("linked", "nowhere"):
        p = cloned(f"land_{at}")
        r = p / "r"
        git(r, "switch", "-qc", "other"), commit(r, "other")
        if at == "linked":
            git(r, "worktree", "add", "-q", ".github/worktrees/m", "main")
        else:  # the oldest protocol lets a fetch ask for less
            git(r, "config", "protocol.version", "0")
        commit(worktree(r, "w", start="main"), "new")
        q = twin_of(p)
        push(p, {"theirs": "x\n"}), share_origin(p, q)
        m = q / "r/.github/worktrees/m"
        at == "linked" or git(q / "r", "worktree", "add", "-q", m, "main")
        want = plain_land(q, at=m)
        at == "linked" or git(q / "r", "worktree", "remove", m)
        same(land(p)["commit"], want, at)
        answer(p, "trash", "--purge", "--days", "0")
        same(differ(state(p), state(q)), {}, at)
    p = cloned("land_main_in_rebase")
    commit(p / "r", "1"), commit(p / "r", "2"), git(p / "r", "push", "-q", "origin", "main")
    commit(worktree(p / "r", "w"), "new")
    git(p / "r", "rebase", "-q", "-f", "--exec", "false", "HEAD~1", ok=False)
    refused_land(p, "rebase")
    p = cloned("land_main_in_update_refs")
    r = p / "r"
    commit(r, "1"), git(r, "push", "-q", "origin", "main"), commit(worktree(r, "w"), "new")
    git(r, "switch", "-qc", "top"), commit(r, "2"), git(r, "rebase", "-q", "-f", "--update-refs", "--exec", "false", "HEAD~2", ok=False)
    refused_land(p, "blocked")
    p = cloned("land_main_locked")
    commit(worktree(p / "r", "w"), "new"), write(p / "r/.git/index.lock", "")
    refused_land(p, "lock")
    (p / "r/.git/index.lock").unlink(), land(p)


@check("live", "whatever blocks the removal, but commits, stops the landing first: the blockers of phorest list, and nothing changed")
def land_blocked():
    p = cloned("land_blocked")
    r = p / "r"
    names = "changed untracked ignored hidden operation locked nested busy".split()
    ws = {n: worktree(r, n) for n in names}
    for n, w in ws.items():
        commit(w, n)
    write(ws["changed"] / "a.txt", "edit\n"), write(ws["untracked"] / "u"), write(ws["ignored"] / ".env")
    git(ws["hidden"], "update-index", "--skip-worktree", "a.txt"), write(ws["hidden"] / "a.txt", "edit\n")
    git(ws["operation"], "bisect", "start", "HEAD", "HEAD~"), git(r, "worktree", "lock", ws["locked"])
    worktree(r, "inner", at=ws["nested"] / "logs/inner")
    push(p, {"theirs": "x\n"})
    with started() as start:
        pid = start(":", ws["busy"])
        seen = listed(p)
        for n in names:
            doc = refused_land(p, n, name=n)
            same(doc["blockers"], [b for b in seen[str(ws[n])]["blockers"] if b["kind"] != "commits"], n)
            assert n in kinds(doc) and "--force" not in doc["error"], doc
        assert str(pid) in land(p, "busy", 1)["error"]
        text = phorest(p, "land", "untracked")
        same((text.returncode, text.stdout), (1, b""))
        assert "untracked" in text.stderr.decode() and "--force" not in text.stderr.decode(), text.stderr


@check("live", "a program that comes in after the merge keeps the worktree: exit 1 with the commit and the blocker, and a second run ends it")
def land_program_comes():
    p = cloned("land_program_comes")
    r = p / "r"
    w = worktree(r, "w")
    commit(w, "deep/x")
    want = whole(r, w)
    executable(p / "bin/lsof", f"""#!/bin/sh
/usr/sbin/lsof "$@"; code=$?
if [ -e '{r}/.git/worktrees/w/locked' ] && [ ! -e '{p}/pid' ]; then
  cd '{w}/deep' && (/bin/sleep 300 > /dev/null 2>&1 < /dev/null & echo $! > '{p}/pid')
fi
exit $code
""")
    try:
        doc = land(p, code=1, env={"PATH": f"{p}/bin:{lib.ENV['PATH']}"})
        same((set(doc), doc["commit"]), ({"error", "commit", "blockers"}, git(r, "rev-parse", "main")))
        same(kinds(doc), {"busy": [f"sleep {int((p / 'pid').read_text())}"]})
        assert "landed" in doc["error"], doc
        want["refs"] = git(r, "for-each-ref", "--format=%(refname) %(objectname)")
        back(want, r, w)
        doc = land(p, code=1)
        same((set(doc), set(kinds(doc))), ({"error", "blockers"}, {"busy"}))
    finally:
        if (p / "pid").exists():
            os.kill(int((p / "pid").read_text()), signal.SIGKILL)
    time.sleep(0.2)
    same((land(p)["commit"], len(merges(r)), trash(p)[0]["path"]), (None, 1, str(w)))


@check("live", "without a remote, without an answer from origin and ahead of it a branch lands, and with a diverged main it does not")
def land_origins():
    for name in ("no-remote", "unreachable", "ahead", "diverged"):
        p = cloned(f"land_{name}")
        r = p / "r"
        commit(worktree(r, "w"), "new")
        if name in ("ahead", "diverged"):
            commit(r, "own")
        if name in ("unreachable", "diverged"):
            push(p, {"theirs": "x\n"})
        if name == "unreachable":
            git(r, "fetch", "-q", "origin"), shutil.move(p / "origin.git", p / "away")
        if name == "no-remote":
            git(r, "remote", "remove", "origin")
        if name == "diverged":
            refused_land(p, "diverged")
            shutil.move(p / "origin.git", p / "away")
            refused_land(p, "diverged")
            continue
        q = twin_of(p)
        if name == "unreachable":  # the last known main of origin counts
            git(q / "r", "merge", "-q", "--ff-only", "origin/main")
        out = phorest(p, "land", "w", "--json", env=DATES)
        same(out.returncode, 0, out)
        same(b"last known main" in out.stderr, name == "unreachable", out.stderr)
        same(json.loads(out.stdout)["commit"], plain_land(q), name)


@check("rule", "a merged one is only removed, also when it was merged on origin, and squashed, new, detached, unknown and main are refused with the reason")
def land_states():
    p = cloned("land_states")
    r = p / "r"
    ws = {n: worktree(r, n) for n in ("here", "there", "squashed", "new")}
    for n in ("here", "there", "squashed"):
        commit(ws[n], n)
    git(r, "merge", "-q", "--no-ff", "--no-edit", "here"), git(r, "merge", "-q", "--squash", "squashed"), git(r, "commit", "-qm", "squash")
    git(r, "push", "-q", "origin", "main", "there")
    other = p / "other"
    git(p, "clone", "-q", p / "origin.git", other), git(other, "merge", "-q", "--no-ff", "--no-edit", "origin/there"), git(other, "push", "-q", "origin", "main")
    worktree(r, "detached", "--detach")
    commit(r / ".github/worktrees/detached", "lone")
    for n, word in {"squashed": "without a merge", "new": "no commit", "detached": "no branch", "r": "main"}.items():
        refused_land(p, word, name=n)
    same(kinds(land(p, "r", 1))["main"], ["main"])
    same(land(p, "here")["commit"], None)
    same(git(r, "rev-parse", "main"), git(other, "rev-parse", "HEAD"), "main is brought up to date")
    same(land(p, "there")["commit"], None)
    same(git(r, "rev-parse", "main"), git(other, "rev-parse", "HEAD"), "and nothing is merged again")
    same({t["path"] for t in trash(p)}, {str(ws["here"]), str(ws["there"])})
    assert "in the trash already" in land(p, "here", 1)["error"]
    # main is checked out in a linked worktree, and no main at all
    git(r, "switch", "-qc", "side")
    assert "main" in kinds(refused_land(p, name=worktree(r, "m", "-q", start="main")))
    p = place("land_unknown")
    repo(p / "r", "trunk"), commit(worktree(p / "r", "w"), "x")
    assert "which branch is main" in land(p, code=1)["error"]
    for args in (["land"], ["land", "a", "b"], ["land", "w", "--force"]):
        answer(p, *args, code=2)
    same(land(p, "nothing", 1)["matches"], [])


@check("live", "a branch behind main, a rename against an edit, main merged into the branch, and odd names give the commit of plain git")
def land_shapes():
    def behind(r, w):
        commit(w, "new"), commit(r, "later")

    def rename(r, w):
        git(w, "mv", "a.txt", "sub-a.txt"), git(w, "commit", "-qm", "rename"), commit(r, "a.txt", lib.LINES.replace("line 9\n", "line 9 edited\n"))

    def edit(r, w):
        commit(w, "a.txt", lib.LINES.replace("line 9\n", "line 9 edited\n")), git(r, "mv", "a.txt", "z.txt"), git(r, "commit", "-qm", "rename")

    def main_in_branch(r, w):
        commit(w, "new"), commit(r, "later"), git(w, "merge", "-q", "--no-edit", "main"), commit(w, "more"), commit(r, "last")

    def deletes(r, w):
        git(w, "rm", "-q", "a.txt"), git(w, "commit", "-qm", "gone"), commit(w, "a.txt/now-a-folder")

    def empty(r, w):
        git(w, "commit", "-q", "--allow-empty", "-m", "nothing")

    for f in (behind, rename, edit, main_in_branch, deletes, empty):
        branch = "it's/ü" if f is behind else "w"
        p = cloned(f"land_shape_{f.__name__}")
        f(p / "r", worktree(p / "r", "w", "-b", branch))
        q = twin_of(p)
        same(land(p)["commit"], plain_land(q, branch), f.__name__)
        answer(p, "trash", "--purge", "--days", "0")
        same(differ(state(p), state(q)), {}, f.__name__)


@check("live", "the owner's merge drivers, attributes and rename settings decide a landing as they do in git merge, wherever main is")
def land_settings():
    append = lambda d, text, name="list": commit(d, name, "one\ntwo\n" + text, f"add {text}")
    for name in ("driver", "origin brings the attributes", "another branch is checked out", "renames off"):
        p = cloned(f"land_set_{name.replace(' ', '_')}")
        r = p / "r"
        append(r, ""), git(r, "push", "-q", "origin", "main")
        if name == "driver":
            commit(r, ".gitattributes", "list merge=mine\n")
            executable(p / "driver", '#!/bin/sh\ncat "$1" "$2" > "$1.x" && mv "$1.x" "$1"\n')
            git(r, "config", "merge.mine.driver", f"{p}/driver %A %B")
        if name == "another branch is checked out":
            git(r, "branch", "bare"), commit(r, ".gitattributes", "list merge=union\n")
        w = worktree(r, "w")
        if name == "renames off":
            git(r, "config", "merge.renames", "false")
            git(w, "mv", "a.txt", "z.txt"), git(w, "commit", "-qm", "rename"), commit(r, "a.txt", lib.LINES + "more\n")
            assert lib.run(["git", "merge", "--no-edit", "w"], twin_of(p) / "r").returncode, "git finds a conflict"
            refused_land(p, "conflict")
            continue
        append(w, "mine\n")
        q = p
        if name == "origin brings the attributes":
            q = twin_of(p)
            push(p, {".gitattributes": "list merge=union\n", "list": "one\ntwo\ntheirs\n"}), share_origin(p, q)
        else:
            append(r, "theirs\n")
            q = twin_of(p)
        if name == "another branch is checked out":
            git(r, "switch", "-q", "bare")
        same(land(p)["commit"], plain_land(q), name)
        assert {"mine", "theirs"} <= set(git(r, "show", "main:list").split()), name




@check("live", "killed while git still writes the files, a landing says what is in the way until that git ends, and then it goes on")
def land_killed_writing():
    p = cloned("land_killed_writing")
    r = p / "r"
    w = worktree(r, "w")
    commit(w, "a-new"), commit(w, "slow"), commit(w, "z-new")
    want = files(w)
    git(r, "config", "filter.slow.smudge", f"touch '{p}/reached'; while [ ! -e '{p}/go' ]; do sleep 0.1; done; cat")
    write(r / ".git/info/attributes", "slow filter=slow\n")
    x = subprocess.Popen([lib.PHOREST, "land", "w"], cwd=p, env={**lib.ENV, "PHOREST_ROOT": str(p)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.time() + 60
        while not (p / "reached").exists():
            assert x.poll() is None and time.time() < end
            time.sleep(0.05)
        x.kill(), x.wait()
        assert "lock" in land(p, code=1)["error"]
        same(files(w), want)
    finally:
        write(p / "go")
    while (r / ".git/index.lock").exists() or not merges(r):
        assert time.time() < end + 60
        time.sleep(0.05)
    time.sleep(0.2)
    same((land(p)["commit"], len(merges(r)), git(r, "status", "--porcelain")), (None, 1, ""))


@check("live", "Ctrl-C in a terminal while git writes the files of main leaves main whole, and a second run ends the landing")
def land_ctrl_c():
    p = cloned("land_ctrl_c")
    r = p / "r"
    w = worktree(r, "w")
    commit(w, "a-new"), commit(w, "slow"), commit(w, "z-new")
    want = files(w)
    git(r, "config", "filter.slow.smudge", f"touch '{p}/reached'; while [ ! -e '{p}/go' ]; do sleep 0.1; done; cat")
    write(r / ".git/info/attributes", "slow filter=slow\n")
    main, side = pty.openpty()

    def own():  # as a program that a shell has started in the foreground
        os.setsid()
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)

    x = subprocess.Popen([lib.PHOREST, "land", "w", "--json"], cwd=p, env={**lib.ENV, "PHOREST_ROOT": str(p)}, stdin=side, stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=own)
    try:
        end = time.time() + 60
        while not (p / "reached").exists():
            assert x.poll() is None and time.time() < end
            time.sleep(0.05)
        os.write(main, b"\x03")
        os.read(main, 100)  # the ^C that it shows. On macOS a program does not end before somebody has read that.
        time.sleep(0.5)
    finally:
        write(p / "go")
        out, err = x.communicate(timeout=60)
        os.close(main), os.close(side)
    same((git(r, "status", "--porcelain"), (r / ".git/index.lock").exists()), ("", False), "main is whole")
    same({f: files(r).get(f) for f in want}, want)
    doc = json.loads(out)
    same((x.returncode, doc["commit"], merges(r)), (1, git(r, "rev-parse", "main"), [doc["commit"]]), err)
    assert "signal" in doc["error"] and files(w) == want, doc
    same((land(p)["commit"], len(merges(r)), w.exists()), (None, 1, False))


@check("live", "Ctrl-C at any git call of a landing leaves main as it was or whole, and a second run ends it with one merge commit")
def land_ctrl_c_anywhere():
    base = cloned("land_ctrl_c_anywhere")
    write(base / "r/b.txt", "edited\n")
    w = worktree(base / "r", "w")
    commit(w, "new"), commit(w, "a.txt", lib.LINES.replace("line 3\n", "mine\n"))
    push(base, {"theirs": "x\n"})
    q = twin_of(base)
    plain_land(q)
    want = state(q)

    def pressed(p, at, when):
        """Runs land in a group of its own and presses at this call. What is in that group dies of it, as at a terminal."""
        for name, real in (("git", "/usr/bin/git"), ("lsof", "/usr/sbin/lsof")):
            executable(p / "bin" / name, f"""#!/bin/sh
echo "{name} $(printf '%s ' "$@" | tr '\\n' ' ')" >> '{p}/calls'
[ $(wc -l < '{p}/calls') -eq {at} ] || exec {real} "$@"
[ {when} = before ] && kill -INT -$PPID
{real} "$@"; code=$?
[ {when} = after ] && kill -INT -$PPID
exit $code
""")
        env = {**lib.ENV, **DATES, "PHOREST_ROOT": str(p), "PATH": f"{p}/bin:{lib.ENV['PATH']}", "PHOREST_JOBS": "1"}
        x = subprocess.run([lib.PHOREST, "land", "w", "--json"], cwd=p, env=env, stdin=subprocess.DEVNULL, capture_output=True, start_new_session=True, timeout=60)
        return x, (p / "calls").read_text().splitlines()

    x, calls = pressed(moved(base, place("land_ctrl_c_0")), 0, "never")
    same(x.returncode, 0, x.stderr)
    points = [(i + 1, when) for i, c in enumerate(calls) if re.search(CHANGING, c) for when in ("before", "after")]
    assert any("merge --ff-only" in calls[at - 1] for at, _ in points), calls

    def one(point):
        at, when = point
        p = moved(base, place(f"land_ctrl_c_{at}_{when}"))
        r, what = p / "r", f"pressed {when} {calls[at - 1]!r}"
        pressed(p, at, when)
        same((git(r, "status", "--porcelain"), (r / ".git/index.lock").exists()), (" M b.txt", False), what)
        t = land_again(p, what)
        same(len(merges(r)), 1, what)
        answer(p, "trash", "--purge", "--days", "0")
        assert purged(t), what
        same(differ(state(p), want), {}, what)
        shutil.rmtree(p)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(one, points))


@check("live", "the merge commit is signed when commit.gpgSign says so, as git merge signs it, and nothing moves when the signer fails")
def land_signed():
    p = cloned("land_signed")
    r = p / "r"
    commit(worktree(r, "w"), "new")
    executable(p / "signer", f'#!/bin/sh\necho "$@" >> "{p}/asked"\ncat > /dev/null\n[ -e "{p}/shut" ] && exit 1\necho "[GNUPG:] SIG_CREATED D" >&2\necho "-----BEGIN PGP SIGNATURE-----"\necho\necho fake\necho "-----END PGP SIGNATURE-----"\n')
    git(r, "config", "gpg.program", p / "signer"), git(r, "config", "user.signingKey", "mykey"), git(r, "config", "commit.gpgSign", "yes")
    q = twin_of(p)
    git(q / "r", "config", "gpg.program", p / "signer")
    write(p / "shut")
    refused_land(p, "sign")
    (p / "shut").unlink()
    doc = land(p)
    assert "gpgsig" in git(r, "cat-file", "commit", "main")
    same(doc["commit"], plain_land(q))
    asked = (p / "asked").read_text().splitlines()
    assert len(asked) == 3 and all("mykey" in x for x in asked), asked


@check("live", "the hooks pre-merge-commit and commit-msg are named when git would run them, and have not run")
def land_hooks():
    def named(p, *names, **kw):
        out = phorest(p, "land", "w", "--json", **kw)
        same(out.returncode, 0, out)
        said = out.stderr.decode()
        same([n in said for n in ("pre-merge-commit", "commit-msg")], [n in names for n in ("pre-merge-commit", "commit-msg")], said)
        assert not (p / "ran").exists()

    for name in ("folder", "hooksPath", "switched off", "none", "settings", "settings, off"):
        p = cloned(f"land_hooks_{name.replace(', ', '_').replace(' ', '_')}")
        r = p / "r"
        w = worktree(r, "w")
        folder = r / ("team/hooks" if name == "hooksPath" else ".git/hooks")
        if name.startswith("settings"):
            git(r, "config", "hook.mine.event", "commit-msg"), git(r, "config", "hook.mine.command", f"echo commit-msg >> '{p}/ran'; :")
            git(r, "config", "hook.mine.enabled", str(name == "settings").lower())
        for h in ("pre-merge-commit", "commit-msg") if name in ("folder", "hooksPath", "switched off") else ("pre-commit",):
            write(folder / h, f"#!/bin/sh\necho {h} >> '{p}/ran'\n"), (folder / h).chmod(0o644 if name == "switched off" else 0o755)
        if name == "hooksPath":
            git(r, "config", "core.hooksPath", "team/hooks")
        git(w, "commit", "-q", "--allow-empty", "--no-verify", "-m", "x")
        # The reference: what a plain merge runs. git runs the hooks in settings since 2.54, and there the twin has its own path.
        q = twin_of(p)
        git(q / "r", "merge", "-q", "--no-ff", "--no-edit", "w")
        ours = [h for d in (p, q) if (d / "ran").exists() for h in (d / "ran").read_text().split()]
        if name == "settings":
            same(ours, ["commit-msg"] if git(r, "hook", "list", "commit-msg", ok=False) else [], name)
        else:
            same(ours, ["pre-merge-commit", "commit-msg"] if name in ("folder", "hooksPath") else [], name)
        (p / "ran").unlink(missing_ok=True)
        named(p, *ours)
        if ours:
            answer(p, "restore", trash(p)[0]["id"])
            named(p)  # nothing is merged now, so no hook was passed over


@check("live", "a branch whose commits all came by cherry-pick is known as landed after a kill, and one that is new with its name is not")
def land_cherry_picked():
    p = cloned("land_cherry_picked")
    r = p / "r"
    git(r, "switch", "-qc", "side"), commit(r, "picked"), git(r, "switch", "-q", "main")
    w = worktree(r, "w")
    # Without a commit of its own in the reflog the list calls it new once main has it.
    commit(r, "later"), git(w, "cherry-pick", "side")
    base = twin_of(p)
    cut = Cut(p)
    calls = cut(p, "land", "w")
    at = next(i for i, c in enumerate(calls) if " merge --ff-only" in c) + 1
    p = moved(base, place("land_cherry_picked_2"))
    r = p / "r"
    Cut(p)(p, "land", "w", at=at, when="after")
    same((len(merges(r)), listed(p)[str(r / ".github/worktrees/w")]["state"]), (1, "new"))
    worktree(r, "fresh", start="w")
    refused_land(p, "no commit", name="fresh")
    same((land(p)["commit"], len(merges(r)), len(trash(p))), (None, 1, 1))


@check("rule", "the text of land shows the commit, where the worktree is, and how far main is ahead of origin, in the colours of the look")
def land_text():
    p = cloned("land_text")
    r = p / "r"
    for n in ("one", "two", "three"):
        commit(worktree(r, n), n)
    lines = lib.cells(on_terminal(p, "land", "one", env={"PH_PANE": "x"}))
    text = ["".join(c[0] for c in l) for l in lines]
    neon = " ".join("".join(c[0] for c in l if c[1] == (184, 44, 255)) for l in lines)
    assert git(r, "rev-parse", "main")[:10] in neon and trash(p)[0]["id"] in neon, text
    assert len({len(l) for l in lines}) == 1 and "2 commits ahead of origin" in text[-1] and "nothing is pushed" in text[-1], text
    out = phorest(p, "land", "two")
    same((out.returncode, out.stderr), (0, b""))
    text = out.stdout.decode()
    assert b"\x1b" not in out.stdout and "4 commits ahead of origin" in text and git(r, "rev-parse", "main")[:10] in text, text
    git(r, "remote", "remove", "origin")
    text = phorest(p, "land", "three").stdout.decode()
    assert "nothing is pushed" in text and "ahead" not in text, text


@check("live", "somebody who switches the main checkout to another branch at the last moment does not get the landing on that branch")
def land_switched():
    p = cloned("land_switched")
    r = p / "r"
    git(r, "branch", "other"), commit(worktree(r, "w"), "new")
    other = git(r, "rev-parse", "other")
    executable(p / "bin/git", f"""#!/bin/sh
case "$*" in *" commit-tree "*) /usr/bin/git -C '{r}' switch -q other;; esac
exec /usr/bin/git "$@"
""")
    doc = land(p, env={"PATH": f"{p}/bin:{lib.ENV['PATH']}"})
    same((git(r, "branch", "--show-current"), git(r, "rev-parse", "other"), git(r, "rev-parse", "main")), ("other", other, doc["commit"]))
    same((git(r, "status", "--porcelain"), (r / "new").exists()), ("", False))
