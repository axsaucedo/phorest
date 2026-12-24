#!/usr/bin/env python3
"""Spike 7: what git does to our files when we land a branch and bring main up to date.

Prints one Markdown table per question. Name one or more (ignored dirty updating conflicts deaths shapes hooks making)
to run only those. Everything happens in throwaway repositories under ./tmp.
"""
import hashlib, os, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
(ROOT / "tmp").mkdir(exist_ok=True)
T = Path(tempfile.mkdtemp(prefix="spike-07-", dir=ROOT / "tmp"))
# Built from nothing, so no inherited GIT_* variable or token can reach a fixture.
# A ceiling does not apply to a search that starts in the ceiling itself, so the parent is named too.
ENV = dict(PATH=os.environ["PATH"], HOME=str(T), XDG_CONFIG_HOME=str(T), GIT_CONFIG_GLOBAL=str(T / "gitconfig"),
           GIT_CONFIG_NOSYSTEM="1", GIT_CEILING_DIRECTORIES=f"{T}:{T.parent}", GIT_TERMINAL_PROMPT="0",
           GIT_EDITOR="false", LC_ALL="C")
(T / "gitconfig").write_text("[user]\nname = t\nemail = t@example.invalid\n[init]\ndefaultBranch = main\n")
WT = ".github/worktrees"
count = 0


class R:
    def __init__(self, code, out):
        self.code, self.out = code, out.strip()

    def __str__(self):
        lines = [l for l in self.out.splitlines() if l.startswith(("error", "fatal", "CONFLICT", "Already", "Not committing"))]
        text = (lines or self.out.splitlines() or [""])[0].replace(str(T), "T").replace("|", "/")
        return f"exit {self.code}" + (f", '{text[:110]}'" if self.code or lines else "")


def git(cwd, *args, timeout=30):
    assert Path(cwd).resolve().is_relative_to(T), cwd
    p = subprocess.Popen(["git", *args], cwd=cwd, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, errors="surrogateescape", start_new_session=True)
    try:
        out = p.communicate(timeout=timeout)[0]
        return R(p.returncode, out)
    except subprocess.TimeoutExpired:
        # The whole group: killing git alone leaves its ssh child running.
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        return R(124, "timed out")


def must(cwd, *args):
    r = git(cwd, *args)
    assert r.code == 0, (args, r.out)
    return r.out


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def commit(cwd, files, msg="change"):
    for name, text in files.items():
        put(Path(cwd) / name, text)
        must(cwd, "add", "-f", name)
    must(cwd, "commit", "-qm", msg)


def repo():
    global count
    count += 1
    d = T / str(count)
    if count > 1:
        # Copying the first one is much faster than eight git calls on a loaded machine.
        shutil.copytree(T / "1", d, symlinks=True)
        conf = d / "main/.git/config"
        conf.write_text(conf.read_text().replace(f"{T}/1/", f"{d}/"))
        return d / "main"
    d.mkdir()
    must(d, "init", "-q", "--bare", "origin.git")
    must(d, "clone", "-q", "origin.git", "main")
    m = d / "main"
    commit(m, {"a.txt": "one\ntwo\nthree\n", "b.txt": "b\n", ".gitignore": "data.local\nlogs\n"}, "base")
    must(m, "push", "-q", "origin", "main")
    with open(m / ".git/info/exclude", "a") as f:
        f.write(f"/{WT}/\n")
    return repo()  # the first one stays untouched, as the one to copy


def branch(m, files, name="feat"):
    must(m, "worktree", "add", "-q", "-b", name, f"{WT}/{name}", "main")
    if files:
        commit(m / WT / name, files, name)
    return m / WT / name


def upstream(m, files):
    """Someone else pushes to origin's main."""
    other = m.parent / f"other{time.time_ns()}"
    must(m.parent, "clone", "-q", "origin.git", other.name)
    commit(other, files, "upstream")
    must(other, "push", "-q", "origin", "main")


def snap(m):
    s = {}
    for base, dirs, files in os.walk(m):
        dirs[:] = [d for d in dirs if d != ".git" and not (Path(base) / d / ".git").exists()]
        for f in files:
            p = Path(base) / f
            s[str(p.relative_to(m))] = hashlib.sha256(p.read_bytes()).hexdigest() + oct(p.stat().st_mode)
    g = Path(must(m, "rev-parse", "--absolute-git-dir"))
    s["(index)"] = git(m, "ls-files", "-s").out
    s["(refs)"] = must(m, "for-each-ref") + must(m, "rev-parse", "HEAD")
    for x in ("MERGE_HEAD", "MERGE_MSG", "MERGE_MODE", "AUTO_MERGE", "index.lock"):
        s[f"({x})"] = (g / x).exists()
    return s


def diff(a, b):
    d = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    return "identical" if not d else "differs: " + ", ".join(d)


def table(title, *heads):
    print(f"\n### {title}\n\n| " + " | ".join(heads) + " |\n|" + "---|" * len(heads))


def row(*cells):
    print("| " + " | ".join(str(c).replace("\n", " ") for c in cells) + " |", flush=True)


def in_the_way(m, target):
    """A check of our own: paths the target adds to HEAD where something already sits on disk."""
    r = git(m, "merge-tree", "--write-tree", "HEAD", target)
    assert r.code == 0, r.out
    out = must(m, "diff-tree", "-r", "-z", "--no-renames", "--diff-filter=A", "--name-only", "HEAD", r.out.split()[0])
    hits = set()
    for p in filter(None, out.split("\0")):
        for q in [Path(p), *Path(p).parents][:-1]:
            full = m / q
            if os.path.lexists(full) and (str(q) == p or full.is_symlink() or not full.is_dir()):
                hits.add(str(q))
    return sorted(hits)


# --- the sequences we would recommend ---

def where(m, name="main"):
    path = None
    for f in must(m, "worktree", "list", "--porcelain", "-z").split("\0"):
        if f.startswith("worktree "):
            path = Path(f[9:])
        if f == f"branch refs/heads/{name}":
            return path


def update(m, timeout=30):
    if git(m, "remote", "get-url", "origin").code:
        return "no remote, main left as it is"
    r = git(m, "fetch", "-q", "origin", timeout=timeout)
    note = "" if r.code == 0 else f"fetch failed ({r.code}), "
    ahead, behind = map(int, must(m, "rev-list", "--left-right", "--count", "refs/heads/main...refs/remotes/origin/main").split())
    if ahead and behind:
        return note + "diverged, stop"
    if not behind:
        return note + ("ahead, nothing to do" if ahead else "nothing to do")
    at = where(m)
    if at is None:
        r = git(m, "fetch", "-q", ".", "refs/remotes/origin/main:refs/heads/main")
    elif not at.exists():
        return note + "main's folder is missing, stop"
    else:
        r = git(at, "merge", "-q", "--ff-only", "--no-overwrite-ignore", "--no-autostash", "refs/remotes/origin/main")
    return note + ("fast-forwarded" if r.code == 0 else f"stop, {r}")


def land(m, name="feat", die=None):
    tip = must(m, "rev-parse", f"refs/heads/{name}")
    wt, at = where(m, name), where(m)
    if wt and must(wt, "status", "--porcelain", "--untracked-files=normal", "--ignored"):
        return "stop, worktree is not clean"
    if git(m, "merge-base", "--is-ancestor", tip, "refs/heads/main").code == 0:
        if tip in must(m, "rev-list", "--first-parent", "refs/heads/main").split():
            return "stop, no commits of its own"
        done = "already merged"
    else:
        old = must(m, "rev-parse", "refs/heads/main")
        r = git(m, "merge-tree", "--write-tree", "refs/heads/main", tip)
        if r.code:
            return "stop, conflict"
        # The merge commit is made first, without touching any checkout. Main then only moves forward to it,
        # and a fast-forward is the one merge where git honours --no-overwrite-ignore.
        c = must(m, "commit-tree", r.out.split()[0], "-p", old, "-p", tip, "-m", f"Merge branch '{name}'")
        if at is None:
            r = git(m, "update-ref", "-m", f"land {name}", "refs/heads/main", c, old)
        else:
            r = git(at, "merge", "-q", "--ff-only", "--no-overwrite-ignore", "--no-autostash", c)
        if r.code:
            return f"stop, {r}"
        done = "merged"
    if die == "after merge":
        return "died"
    if wt:
        must(m, "worktree", "remove", str(wt))
    if die == "after remove":
        return "died"
    must(m, "update-ref", "-d", f"refs/heads/{name}", tip)
    return done + ", worktree and branch gone"


def new(m, name):
    said = update(m)
    if "stop" in said:
        return said
    path = f"{WT}/{name}"
    # A path inside the folder, because a pattern ending in a slash does not match a folder that does not exist yet.
    if git(m, "check-ignore", "-q", f"{path}/x").code:
        ex = Path(must(m, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
        ex.parent.mkdir(exist_ok=True)
        text = ex.read_text() if ex.exists() else ""
        ex.write_text(text + ("\n" if text and not text.endswith("\n") else "") + f"/{WT}/\n")
        said += ", exclude line added"
    r = git(m, "worktree", "add", "-q", "--no-track", "-b", name, path, "refs/heads/main")
    return f"{said}, {r}, there: {where(m, name) == m / path}"


# --- the questions ---

def ignored():
    table("1. An ignored file sits where an incoming commit adds a tracked one", "command", "result", "our file")
    cmds = [["merge", "--no-ff", "--no-edit"], ["merge", "--no-ff", "--no-edit", "--no-overwrite-ignore"],
            ["merge", "--no-ff", "--no-edit", "-s", "resolve", "--no-overwrite-ignore"],
            ["merge", "--ff-only"], ["merge", "--ff-only", "--no-overwrite-ignore"],
            ["pull", "--ff-only"], ["reset", "--keep"], ["read-tree", "-m", "-u", "HEAD"],
            ["checkout", "--detach"], ["checkout", "--no-overwrite-ignore", "--detach"]]
    for c in cmds:
        m = repo()
        if c[0] == "pull":
            upstream(m, {"data.local": "THEIRS"})
        else:
            branch(m, {"data.local": "THEIRS"})
        (m / "data.local").write_text("MINE")
        r = git(m, *c, *(["origin", "main"] if c[0] == "pull" else ["feat"]))
        row("`git " + " ".join(c) + "`", r, "kept" if (m / "data.local").read_text() == "MINE" else "**overwritten**")

    table("2. Our own check, and what git does without it", "what is on disk, ignored", "incoming adds", "our check says",
          "`merge --no-ff --no-overwrite-ignore`", "`merge --ff-only --no-overwrite-ignore`", "our land")
    for disk, inc in (("data.local", "data.local"), ("logs/run.txt", "logs"), ("logs", "logs/run.txt"),
                      ("DATA.LOCAL", "data.local"), ("logs/run.txt", "logs/other.txt"), (None, "data.local")):
        res = []
        for ff in ("--no-ff", "--ff-only", None):
            m = repo()
            branch(m, {inc: "THEIRS"})
            if disk:
                put(m / disk, "MINE")
            hits = in_the_way(m, "feat")
            r = git(m, "merge", ff, *(["--no-edit"] if ff == "--no-ff" else []), "--no-overwrite-ignore", "feat") if ff else land(m)
            kept = not disk or ((m / disk).is_file() and (m / disk).read_text() == "MINE")
            res.append((f"exit {r.code}" if ff else r.split(",")[0]) + ("" if not disk else ", kept" if kept else ", **lost**"))
        row(disk or "nothing", inc, hits or "clear", *res)


def dirty():
    table("3. Other work in the main checkout. The branch changes a.txt and adds new.txt", "main has", "command", "result", "our work", "state after a refusal")
    cases = {"untracked new.txt": ("new.txt", 0), "edited a.txt": ("a.txt", 0), "edited b.txt": ("b.txt", 0),
             "staged a.txt": ("a.txt", 1), "staged b.txt": ("b.txt", 1)}
    for auto in (False, True):
        for name, (f, staged) in cases.items():
            for ff in ("--no-ff", "--ff-only", "our land"):
                if auto and name not in ("edited a.txt", "staged b.txt"):
                    continue
                m = repo()
                branch(m, {"a.txt": "one\ntwo\nTHEIRS\n", "new.txt": "THEIRS"})
                (m / f).write_text("MINE")
                if staged:
                    must(m, "add", f)
                if auto:
                    must(m, "config", "merge.autoStash", "true")
                before = snap(m)
                r = land(m) if ff == "our land" else git(m, "merge", ff, *(["--no-edit"] if ff == "--no-ff" else []), "feat")
                kept = (m / f).read_text() == "MINE"
                status = git(m, "status", "--porcelain").out.replace("\n", "; ")
                row(name + (", merge.autoStash=true" if auto else ""), ff, r,
                    ("kept" if kept else "**not in place**") + f", stashes {len(git(m, 'stash', 'list').out.splitlines())}, status '{status}'",
                    diff(before, snap(m)) if "stop" in str(r) or getattr(r, "code", 0) else "-")


def updating():
    table("4. Bringing main up to date", "main is checked out", "main is", "plain `git fetch origin main:main`", "our sequence", "main equals origin/main, tree")
    slow = T / "slow-ssh"
    slow.write_text("#!/bin/sh\nexec sleep 60\n")
    slow.chmod(0o755)
    for place in ("main checkout", "linked worktree", "nowhere", "in a deleted folder"):
        for state in ("behind", "ahead", "diverged", "no remote", "unreachable", "hanging"):
            if place == "in a deleted folder" and state != "behind" or state == "hanging" and place != "nowhere":
                continue
            out = []
            for plain in (True, False):
                m = repo()
                if state in ("ahead", "diverged"):
                    commit(m, {"local.txt": "x"})
                if place != "main checkout":
                    must(m, "switch", "-qc", "other")
                if place in ("linked worktree", "in a deleted folder"):
                    must(m, "worktree", "add", "-q", "../linked", "main")
                if place == "in a deleted folder":
                    shutil.rmtree(m.parent / "linked")
                if state in ("behind", "diverged"):
                    upstream(m, {"up.txt": "x"})
                if state == "no remote":
                    must(m, "remote", "remove", "origin")
                if state == "unreachable":
                    must(m, "remote", "set-url", "origin", str(T / "nothing-here.git"))
                if state == "hanging":
                    must(m, "remote", "set-url", "origin", "ssh://example.invalid/x")
                    must(m, "config", "core.sshCommand", str(slow))
                # Long enough for a loaded machine, except where the wait itself is the case.
                wait = 2 if state == "hanging" else 30
                out.append(git(m, "fetch", "origin", "main:main", timeout=wait) if plain else update(m, timeout=wait))
            same = git(m, "rev-parse", "main").out == git(m, "rev-parse", "origin/main").out
            at = where(m) or m
            tree = "missing" if not at.exists() else "dirty" if git(at, "status", "--porcelain").out else "clean"
            row(place, state, *out, f"{'yes' if same else 'no'}, {tree}")
    m = repo()
    upstream(m, {"up.txt": "x"})
    must(m, "fetch", "-q", "origin")
    must(m, "update-ref", "refs/heads/main", "origin/main")
    row("main checkout", "behind, moved with `update-ref`", "-", "-", f"yes, status '{git(m, 'status', '--porcelain').out}'")


def conflicts():
    table("5. A conflict, and the way back", "main has", "merge", "after `merge --abort`")
    for name, f in (("nothing else", None), ("edited b.txt", "b.txt"), ("untracked note.txt", "note.txt"),
                    ("ignored data.local, which the branch tracks", "data.local")):
        m = repo()
        branch(m, {"a.txt": "one\nTHEIRS\nthree\n", "data.local": "THEIRS"})
        commit(m, {"a.txt": "one\nOURS\nthree\n"})
        if f:
            (m / f).write_text("MINE")
        before = snap(m)
        predicted = git(m, "merge-tree", "--write-tree", "main", "feat").code
        untouched = diff(before, snap(m))
        r = git(m, "merge", "--no-ff", "--no-edit", "--no-overwrite-ignore", "feat")
        a = git(m, "merge", "--abort")
        row(name, r, f"{a}, {diff(before, snap(m))}")
    before = snap(m)
    row("(same)", f"our land: {land(m)}, {diff(before, snap(m))}", "not needed")
    row("(same)", f"asked first: `merge-tree --write-tree` exit {predicted}, files, index and refs {untouched}", "not needed")


def deaths():
    table("6. The process dies", "when", "what is left", "run again")
    for die in ("after merge", "after remove"):
        m = repo()
        branch(m, {"new.txt": "x"})
        land(m, die=die)
        head = must(m, "rev-parse", "main")
        left = f"worktree {'there' if where(m, 'feat') else 'gone'}, branch there"
        plain = git(m, "merge", "--no-ff", "--no-edit", "feat")
        row(die, left, f"plain merge: {plain}; ours: {land(m)}; main moved: {must(m, 'rev-parse', 'main') != head}")
    m = repo()
    branch(m, {"new.txt": "x"})
    before = snap(m)
    hook(m, "pre-merge-commit", "kill -9 $PPID")
    r = git(m, "merge", "--no-ff", "--no-edit", "feat")
    left = diff(before, snap(m))
    (m / ".git/hooks/pre-merge-commit").unlink()
    row("in the merge, before its commit (kill -9)", f"exit {r.code}, {left}",
        f"plain merge: {git(m, 'merge', '--no-ff', '--no-edit', 'feat')}; ours: {land(m)}; then abort {git(m, 'merge', '--abort')}, {diff(before, snap(m))}")
    for ours in (False, True):
        m = repo()
        # A filter that sleeps holds git in the middle of writing files, so the kill always lands there.
        branch(m, {"a-new.txt": "x", "slow.txt": "x"})
        flag = m.parent / "flag"
        must(m, "config", "filter.slow.smudge", f"touch '{flag}'; sleep 60")
        put(m / ".git/info/attributes", "slow.txt filter=slow\n")
        before = snap(m)
        cmd = ["merge", "--no-ff", "--no-edit", "feat"]
        if ours:
            c = must(m, "commit-tree", "feat^{tree}", "-p", "main", "-p", "feat", "-m", "land")
            cmd = ["merge", "--ff-only", "--no-overwrite-ignore", c]
        p = subprocess.Popen(["git", *cmd], cwd=m, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        for _ in range(300):
            if flag.exists():
                break
            time.sleep(0.1)
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        (m / ".git/info/attributes").unlink()
        left = f"point reached: {flag.exists()}, {diff(before, snap(m))}"
        first = land(m) if ours else git(m, *cmd)
        (m / ".git/index.lock").unlink(missing_ok=True)
        second = land(m) if ours else git(m, *cmd)
        row(("our land" if ours else "plain merge") + ", while writing files (kill -9)", left, f"{first}; with the lock removed by hand: {second}")


def shapes():
    table("7. The branch", "branch", "plain `merge --no-ff`", "plain `worktree remove` after it", "our land")
    for name in ("behind main", "no commits of its own", "edited file", "untracked file", "ignored file", "already merged by hand"):
        res = []
        for ours in (False, True):
            m = repo()
            w = branch(m, {} if name == "no commits of its own" else {"new.txt": "x"})
            if name == "behind main":
                commit(m, {"c.txt": "x"})
            f = {"edited file": "a.txt", "untracked file": "u.txt", "ignored file": "data.local"}.get(name)
            if f:
                (w / f).write_text("MINE")
            if name == "already merged by hand":
                must(m, "merge", "-q", "--no-ff", "--no-edit", "feat")
            if ours:
                res.append(land(m))
            else:
                res.append(git(m, "merge", "--no-ff", "--no-edit", "feat"))
                r = git(m, "worktree", "remove", f"{WT}/feat")
                res.append(f"{r}" + (", **file lost**" if f and not (w / f).exists() else ""))
        row(name, *res)
    m = repo()
    branch(m, {"new.txt": "x"})
    must(m, "switch", "-qc", "other")
    r = land(m)
    row("main checked out nowhere", "-", "-", f"{r}; new.txt on main: {git(m, 'cat-file', '-e', 'main:new.txt').code == 0}; parents: {len(must(m, 'log', '-1', '--format=%P', 'main').split())}")
    m = repo()
    w = branch(m, {"new.txt": "x"})
    must(w, "push", "-qu", "origin", "feat")
    commit(w, {"more.txt": "x"})
    must(m, "merge", "-q", "--no-ff", "--no-edit", "feat")
    must(m, "worktree", "remove", f"{WT}/feat")
    row("merged, but its upstream is behind", "-", f"`branch -d`: {git(m, 'branch', '-d', 'feat')}", "-")


def hook(m, name, body):
    p = m / ".git/hooks" / name
    p.parent.mkdir(exist_ok=True)
    p.write_text(f"#!/bin/sh\necho {name} >> \"{m.parent}/ran\"\n{body}\n")
    p.chmod(0o755)


def hooks():
    table("8. Hooks", "command", "hook that fails", "result", "hooks that ran", "left behind")
    names = ("pre-merge-commit", "commit-msg", "post-merge", "post-checkout")
    noff = ["merge", "--no-ff", "--no-edit"]
    for cmd, bad in ((noff + ["feat"], None), (noff + ["feat"], "pre-merge-commit"),
                     (noff + ["--no-verify", "feat"], "pre-merge-commit"), (noff + ["feat"], "post-merge"),
                     (["merge", "--ff-only", "feat"], "pre-merge-commit"),
                     (["worktree", "add", "-q", "-b", "x", f"{WT}/x", "main"], "post-checkout")):
        m = repo()
        branch(m, {"new.txt": "x"})
        before = snap(m)
        for h in names:
            hook(m, h, "exit 1" if h == bad else "")
        r = git(m, *cmd)
        ran = ", ".join((m.parent / "ran").read_text().split()) if (m.parent / "ran").exists() else "none"
        if cmd[0] == "worktree":
            left = f"worktree {'made' if (m / WT / 'x/a.txt').exists() else 'missing'}, branch {'made' if git(m, 'rev-parse', '-q', '--verify', 'x').code == 0 else 'missing'}"
        elif (m / ".git/MERGE_HEAD").exists():
            left = f"merge in progress; abort: {git(m, 'merge', '--abort')}, {diff(before, snap(m))}"
        else:
            left = "merged" if git(m, "merge-base", "--is-ancestor", "feat", "main").code == 0 else "nothing"
        row("`git " + " ".join(cmd) + "`", bad or "none", r, ran, left)
    for bad in ("pre-merge-commit", "post-merge"):
        m = repo()
        branch(m, {"new.txt": "x"})
        for h in names:
            hook(m, h, "exit 1" if h == bad else "")
        r = land(m)
        ran = (m.parent / "ran").read_text().split() if (m.parent / "ran").exists() else ["none"]
        row("our land", bad, r, ", ".join(ran), "-")
    for cmd in (["merge", "--no-ff", "--no-edit", "feat"], ["commit-tree", "feat^{tree}", "-p", "main", "-p", "feat", "-m", "x"],
                ["commit-tree", "-S", "feat^{tree}", "-p", "main", "-p", "feat", "-m", "x"]):
        m = repo()
        branch(m, {"new.txt": "x"})
        r = git(m, "-c", "commit.gpgSign=true", "-c", "gpg.program=/usr/bin/false", *cmd)
        row("`git " + " ".join(cmd) + "`, commit.gpgSign=true and a signer that always fails", "-", r, "-", "asked to sign" if r.code else "**not signed**")


def making():
    table("9. new", "case", "result", "main's status after", "exclude file")

    def show(name, m, r):
        ex = m / ".git/info/exclude"
        row(name, r, git(m, "status", "--porcelain").out or "clean", ex.read_text().splitlines() if ex.exists() else "no file")

    def fresh(text=""):
        m = repo()
        (m / ".git/info/exclude").write_text(text)
        return m

    m = fresh()
    show("plain git, nothing ignores the folder", m, git(m, "worktree", "add", "-q", "-b", "x", f"{WT}/x"))
    m = fresh()
    upstream(m, {"up.txt": "x"})
    show("ours, nothing ignores the folder, main behind", m, new(m, "x"))
    show("ours, a second one", m, new(m, "y"))
    show("ours, a name with a slash", m, new(m, "fix/z"))
    show("ours, the branch exists", m, new(m, "x"))
    show("ours, a branch named like a folder of branches", m, new(m, "fix"))
    m = fresh("*.swp")
    show("ours, exclude has no newline at its end", m, new(m, "x"))
    m = fresh()
    shutil.rmtree(m / ".git/info")
    show("ours, no info folder", m, new(m, "x"))
    m = fresh()
    commit(m, {".gitignore": ".github/worktrees/\n"})
    show("ours, .gitignore covers it", m, new(m, "x"))
    m = fresh()
    upstream(m, {"up.txt": "x"})
    commit(m, {"local.txt": "x"})
    show("ours, main diverged", m, new(m, "x"))
    m = fresh()
    must(m, "remote", "remove", "origin")
    show("ours, no remote", m, new(m, "x"))


try:
    print(git(T, "--version").out)
    for f in (ignored, dirty, updating, conflicts, deaths, shapes, hooks, making):
        if len(sys.argv) == 1 or f.__name__ in sys.argv[1:]:
            f()
finally:
    shutil.rmtree(T, ignore_errors=True)
