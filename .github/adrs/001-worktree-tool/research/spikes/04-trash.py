#!/usr/bin/env python3
"""Spike 4: can a removed worktree be kept in a trash and put back exactly? Run: python3 04-trash.py"""
import hashlib, json, os, shutil, stat, subprocess, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
T = ROOT / "tmp" / "trash"
# An explicit environment: nothing inherited but PATH, so no GIT_* variable can point at a real repository.
ENV = dict(PATH=os.environ["PATH"], HOME=str(T), GIT_CONFIG_GLOBAL=str(T / "gitconfig"), GIT_CONFIG_NOSYSTEM="1",
           GIT_CEILING_DIRECTORIES=str(T), GIT_OPTIONAL_LOCKS="0", GIT_EDITOR="true", LC_ALL="C")


def git(cwd, *a, ok=True, stdin=None):
    r = subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, input=stdin, env=ENV)
    if ok and r.returncode:
        raise RuntimeError(f"git {' '.join(a)}: {r.stderr.strip()}")
    return r


def out(cwd, *a):
    return git(cwd, *a).stdout.strip()


def last(r):
    lines = (r.stderr.strip() or r.stdout.strip()).splitlines()
    return f"exit {r.returncode}" + (f", {lines[-1]}" if lines else "")


# ---------- fixtures

def fixture(name, kind="full"):
    r = T / name / "repo"
    r.mkdir(parents=True)
    git(r, "init", "-qb", "main")
    (r / ".gitignore").write_text(".env\ndata/\n.github/worktrees/\n")
    for f in "abc":
        (r / f).write_text(f * 3 + "\n")
    git(r, "add", "."); git(r, "commit", "-qm", "base")
    if kind == "submodule":
        s = T / name / "lib"
        s.mkdir(); git(s, "init", "-qb", "main"); (s / "x").write_text("x\n")
        git(s, "add", "."); git(s, "commit", "-qm", "lib")
        git(r, "submodule", "add", "-q", str(s), "sub"); git(r, "commit", "-qm", "sub")
    w = r / ".github/worktrees/w"
    git(r, "worktree", "add", "-q", "-b", "feat", str(w))
    git(r, "config", "branch.feat.remote", "origin")
    if kind == "submodule":
        git(w, "submodule", "update", "-q", "--init")
        (w / "sub/x").write_text("edited in the submodule\n")
    (w / "a").write_text("first try\n"); git(w, "commit", "-qam", "first try")
    old = out(w, "rev-parse", "HEAD")                     # reachable from reflogs only, after the amend
    (w / "a").write_text("feat\n"); git(w, "commit", "-qa", "--amend", "-m", "feat")
    (w / "b").write_text("stashed\n"); git(w, "stash", "-q")
    if kind == "rebase":
        (r / "a").write_text("main\n"); git(r, "commit", "-qam", "main moves")
        assert git(w, "rebase", "main", ok=False).returncode
    else:
        (w / "b").write_text("staged\n"); git(w, "add", "b")
        (w / "b").write_text("staged, then edited\n")
        (w / "new").write_text("only in the index\n"); git(w, "add", "new"); (w / "new").unlink()
        (w / "c").write_text("modified\n")
    (w / "untracked").write_text("u\n")
    (w / ".env").write_text("SECRET=1\n"); (w / ".env").chmod(0o600)
    (w / "data/deep").mkdir(parents=True); (w / "data/deep/run.log").write_text("log\n")
    (w / "data/readonly").write_text("ro\n"); (w / "data/readonly").chmod(0o444)
    (w / "data/empty").mkdir()
    (w / "run.sh").write_text("#!/bin/sh\n"); (w / "run.sh").chmod(0o755)
    (w / "link").symlink_to("a"); (w / "dangling").symlink_to("/nowhere/at/all")
    (w / "nested").mkdir(); git(w / "nested", "init", "-q"); (w / "nested/n").write_text("n\n")
    for i, p in enumerate(sorted(w.rglob("*"), reverse=True)):  # odd old times, so a copy would show
        if not p.is_symlink():
            os.utime(p, ns=(1_600_000_000_123456789 + i, 1_600_000_000_987654321 + i))
    git(w, "update-index", "-q", "--refresh", ok=False)
    return r, w, old


def admin(w):
    return Path((w / ".git").read_text().removeprefix("gitdir: ").strip())


def snapshot(r, w):
    s = {}
    for p in [w, *w.rglob("*")]:
        rel = str(p.relative_to(w))
        if rel == ".git":
            continue
        st = p.lstat()
        body = os.readlink(p) if p.is_symlink() else hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""
        s["file " + rel] = (stat.filemode(st.st_mode), body, st.st_mtime_ns)
    a = admin(w)
    s["index"] = hashlib.sha256((a / "index").read_bytes()).hexdigest()
    s["HEAD"] = (a / "HEAD").read_text()
    for d in a.glob("rebase-merge/*"):
        s["rebase " + d.name] = d.read_bytes()
    s["branch"] = git(r, "rev-parse", "-q", "--verify", "refs/heads/feat", ok=False).stdout
    s["branch settings"] = git(r, "config", "--get-regexp", "^branch.feat", ok=False).stdout
    s["stash"] = out(r, "stash", "list", "--format=%H %gs")
    for name, cmd in (("status", ["status", "--porcelain=v2", "--branch", "--ignored"]), ("staged content", ["diff", "--cached"])):
        x = git(w, *cmd, ok=False)
        s[name] = (x.returncode, x.stdout)
    return s


def diff(before, after, r, old):
    d = [k for k in before.keys() | after.keys() if before.get(k) != after.get(k)]
    if git(r, "cat-file", "-e", old, ok=False).returncode:
        d.append("commit known only to the reflog")
    return "identical" if not d else "LOST OR CHANGED: " + ", ".join(sorted(d))


# ---------- method 1: stays registered. Every step looks first, so a rerun finishes a half-done job.

class Died(Exception):
    pass


def entries(r):
    """Our trash, read from git alone: the lock reason holds what we need."""
    found = []
    for block in git(r, "worktree", "list", "--porcelain", "-z").stdout.split("\0\0"):
        e = dict((l.split(" ", 1) + [""])[:2] for l in block.strip("\0").split("\0"))
        if e.get("locked", "").startswith("trash "):
            found.append(json.loads(e["locked"][6:]) | {"at": e["worktree"]})
    return found


def step(name, die):
    if name == die:
        raise Died(name)


def trash_path(r, e):
    return Path(out(r, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "worktree-trash" / e["id"]


def rename_and_repair(r, src, dst, die):
    if src.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.rename(src, dst)
    step("rename", die)
    git(r, "worktree", "repair", str(dst))
    step("repair", die)


def trash(r, w, die=None):
    mine = [e for e in entries(r) if e["path"] == str(w)]
    if mine:
        e = mine[0]
    else:
        e = dict(id=f"{w.name}-{time.time_ns()}", path=str(w), time=int(time.time()),
                 branch=git(w, "symbolic-ref", "-q", "HEAD", ok=False).stdout.strip())
        git(r, "worktree", "lock", "--reason", "trash " + json.dumps(e), str(w))
    step("lock", die)
    t = trash_path(r, e)
    rename_and_repair(r, w, t, die)
    if e["branch"]:
        h = out(t, "rev-parse", "HEAD")
        git(t, "update-ref", "--no-deref", "HEAD", h, h)
        step("detach", die)
        if git(r, "rev-parse", "-q", "--verify", e["branch"], ok=False).returncode == 0:
            git(r, "update-ref", "-d", e["branch"], h)       # refuses if the branch moved
    step("branch", die)
    return t


def restore(r, die=None):
    e = entries(r)[0]
    w, t = Path(e["path"]), trash_path(r, e)
    if t.exists() and w.exists():
        raise RuntimeError("refused: the old path is taken")
    here = t if t.exists() else w
    if e["branch"] and git(here, "symbolic-ref", "-q", "HEAD", ok=False).returncode:
        h = out(here, "rev-parse", "HEAD")
        if git(r, "rev-parse", "-q", "--verify", e["branch"], ok=False).stdout.strip() != h:
            git(r, "update-ref", e["branch"], h, "0" * 40)   # refuses if the name was taken since
        step("branch", die)
        git(here, "symbolic-ref", "HEAD", e["branch"])
    step("attach", die)
    rename_and_repair(r, t, w, die)
    git(r, "worktree", "unlock", str(w))


# ---------- method 2: unregistered, we keep git's private folder ourselves

def trash2(r, w):
    t = r / ".git/worktree-trash/two"
    t.mkdir(parents=True)
    a = admin(w)
    git(r, "update-ref", "refs/trash/two", out(w, "rev-parse", "HEAD"))
    os.rename(w, t / "w"); os.rename(a, t / "admin")
    git(r, "branch", "-q", "-D", "feat")
    return t, a


def restore2(r, w, t, a):
    git(r, "update-ref", "refs/heads/feat", "refs/trash/two")
    a.parent.mkdir(exist_ok=True); w.parent.mkdir(parents=True, exist_ok=True)
    os.rename(t / "admin", a); os.rename(t / "w", w)
    git(r, "worktree", "repair", str(w)); git(r, "update-ref", "-d", "refs/trash/two")


# ---------- attacks

def prune(r, w): git(r, "worktree", "prune")
def gc(r, w): git(r, "gc", "-q", "--prune=now")
def expire(r, w): git(r, "reflog", "expire", "--expire=now", "--all"); gc(r, w)
def recreate(r, w):
    git(r, "worktree", "add", "-q", "-b", "feat", str(w))
    git(r, "worktree", "remove", str(w)); git(r, "branch", "-q", "-D", "feat")
def clean(r, w): git(r, "clean", "-qffdx")


def row(*c):
    print("| " + " | ".join(str(x).replace(str(T), "T").replace("\n", " ") for x in c) + " |", flush=True)


def attempt(f):
    try:
        return f()
    except Exception as e:
        return "FAILED: " + (str(e).splitlines() or [repr(e)])[0]


def main():
    shutil.rmtree(T, ignore_errors=True); T.mkdir(parents=True)
    (T / "gitconfig").write_text("[user]\nname=t\nemail=t@t\n[protocol \"file\"]\nallow=always\n[gc]\nauto=0\n")
    n = iter(range(999))

    print("\n## Attack the trash, then restore\n")
    row("attack", "1: registered, locked", "2: unregistered, private folder kept"); row("---", "---", "---")
    for a in (None, prune, gc, expire, recreate, clean):
        cells = []
        r, w, old = fixture(f"a{next(n)}"); b = snapshot(r, w)
        def one():
            trash(r, w); a and a(r, w); restore(r); return diff(b, snapshot(r, w), r, old)
        cells.append(attempt(one))
        r, w, old = fixture(f"a{next(n)}"); b = snapshot(r, w)
        def two():
            x = trash2(r, w); a and a(r, w); restore2(r, w, *x); return diff(b, snapshot(r, w), r, old)
        cells.append(attempt(two))
        row(a.__name__ if a else "none", *cells)

    print("\n## Only a rename, no lock, no repair\n")
    r, w, old = fixture("plain"); os.rename(w, r / ".git/moved"); prune(r, w)
    print("after git worktree prune:", last(git(r, "worktree", "repair", str(r / ".git/moved"), ok=False)))
    print("git gc --prune=now --all:", last(git(r, "gc", "--prune=now", "--all", ok=False)))

    print("\n## Die after a step, attack with prune and gc, rerun\n")
    row("job", "died after", "what rerun and restore give"); row("---", "---", "---")
    for job, steps in (("trash", ["lock", "rename", "repair", "detach", "branch"]), ("restore", ["branch", "attach", "rename", "repair"])):
        for s in steps:
            r, w, old = fixture(f"d{next(n)}"); b = snapshot(r, w)
            def f():
                try:
                    if job == "restore":
                        trash(r, w)
                    (trash if job == "trash" else restore)(*((r, w, s) if job == "trash" else (r, s)))
                    return "did not die, the case is wrong"
                except Died:
                    pass
                prune(r, w); gc(r, w)
                if job == "trash":
                    trash(r, w)
                restore(r)
                return diff(b, snapshot(r, w), r, old)
            row(job, s, attempt(f))

    print("\n## Awkward worktrees\n")
    row("case", "result"); row("---", "---")
    r, w, old = fixture("rebase", "rebase"); b = snapshot(r, w)
    def f():
        trash(r, w); prune(r, w); gc(r, w); restore(r); return diff(b, snapshot(r, w), r, old)
    row("rebase in progress: trash, prune, gc, restore", attempt(f))
    (w / "a").write_text("solved\n"); git(w, "add", "a")
    row("then git rebase --continue", last(git(w, "rebase", "--continue", ok=False)) + "; HEAD is " + out(w, "rev-parse", "--abbrev-ref", "HEAD"))
    r, w, old = fixture("rebase2", "rebase"); trash(r, w)
    row("rebase in the trash, new worktree on its branch", last(git(r, "worktree", "add", str(w), "feat", ok=False)))
    row("rebase in the trash, git branch -D", last(git(r, "branch", "-D", "feat", ok=False)))

    r, w, old = fixture("sub", "submodule"); b = snapshot(r, w)
    row("submodule: git worktree move", last(git(r, "worktree", "move", str(w), str(r / ".git/m"), ok=False)))
    def f():
        t = trash(r, w); s = last(git(t, "status", "--short", ok=False)); prune(r, w); gc(r, w); restore(r)
        return f"in the trash, git status: {s}. Restored: " + diff(b, snapshot(r, w), r, old)
    row("submodule: rename and repair", attempt(f))
    row("submodule after restore, its own git status", last(git(w / "sub", "status", "--short", ok=False)))
    row("submodule: git worktree remove", last(git(r, "worktree", "remove", str(w), ok=False)))

    r, w, old = fixture("locked"); git(r, "worktree", "lock", "--reason", "mine", str(w))
    row("locked by the user: git worktree move", last(git(r, "worktree", "move", str(w), str(r / ".git/m"), ok=False)))
    row("locked by the user: our lock step", attempt(lambda: trash(r, w)))
    r, w, old = fixture("taken"); b = snapshot(r, w); t = trash(r, w)
    git(r, "worktree", "add", "-q", "-b", "feat", str(w))
    row("restore when the path is taken", attempt(lambda: restore(r)))
    git(r, "worktree", "move", str(w), str(w) + "2"); git(w.parent / "w2", "commit", "-q", "--allow-empty", "-m", "newer")
    row("restore when only the branch is taken", attempt(lambda: restore(r)) + f"; trash still there: {t.exists()}")

    print("\n## Where the trash lives\n")
    row("place", "status of the repository", "after git clean -ffdx"); row("---", "---", "---")
    for place in (".git/worktree-trash/x", ".github/worktrees/.trash/x", ".worktree-trash/x"):
        r, w, old = fixture(f"p{next(n)}"); d = r / place; d.parent.mkdir(parents=True)
        git(r, "worktree", "move", str(w), str(d))
        s = out(r, "status", "--short") or "clean"; clean(r, w)
        row(place, s, "kept" if d.exists() else "DELETED")
    r, w, old = fixture("inside"); b = git(w, "status", "--short", "--ignored").stdout; t = trash(r, w)
    row("git status seen from inside the .git trash", "same as before" if git(t, "status", "--short", "--ignored").stdout == b else "differs", "-")

    print("\n## Purge\n")
    row("case", "result"); row("---", "---")
    def state(r, t, h):
        return f"folder left: {t.exists()}, still listed: {len(entries(r))}, commit after gc: {git(r, 'cat-file', '-e', h, ok=False).returncode == 0}"
    r, w, old = fixture("purge1"); t = trash(r, w); h = out(t, "rev-parse", "HEAD")
    a = [last(git(r, "worktree", "remove", *f, str(t), ok=False)) for f in ([], ["-f"], ["-f", "-f"])]
    git(r, "stash", "drop", "-q"); gc(r, w)
    row("git worktree remove, with -f, with -f -f", " / ".join(a) + "; " + state(r, t, h))
    r, w, old = fixture("purge2"); (w / "data/deep").chmod(0o555); t = trash(r, w); h = out(t, "rev-parse", "HEAD")
    row("a read-only folder inside: remove -f -f", last(git(r, "worktree", "remove", "-f", "-f", str(t), ok=False)) + "; " + state(r, t, h))
    row("the same again", last(git(r, "worktree", "remove", "-f", "-f", str(t), ok=False)))
    r, w, old = fixture("purge3"); (w / "data/deep").chmod(0o555); t = trash(r, w); h = out(t, "rev-parse", "HEAD")
    subprocess.run(["chmod", "-R", "u+rwX", str(t)]); shutil.rmtree(t, ignore_errors=True)
    a = last(git(r, "worktree", "remove", "-f", "-f", str(t), ok=False)); git(r, "stash", "drop", "-q"); gc(r, w)
    row("chmod, rm -rf, then remove -f -f of the missing folder", a + "; " + state(r, t, h))
    r, w, old = fixture("purge4"); t = trash(r, w); (t / ".git").unlink()
    row("died half way, .git file already gone: remove -f -f", last(git(r, "worktree", "remove", "-f", "-f", str(t), ok=False)))


try:
    main()
finally:
    subprocess.run(["chmod", "-R", "u+rwX", str(T)])
    shutil.rmtree(T, ignore_errors=True)
