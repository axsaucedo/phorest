#!/usr/bin/env python3
"""Spike 3: can the machine-readable output of git be trusted for odd names, missing worktrees and finding main?"""
import os, shutil, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
TMP = ROOT / "tmp" / "facts"
shutil.rmtree(TMP, ignore_errors=True)
(TMP / "home").mkdir(parents=True)
path = os.environ["PATH"]
# Start from nothing, so no inherited GIT_* variable can point at the real repository.
os.environ.clear()
os.environ.update(
    PATH=path, HOME=str(TMP / "home"), GIT_CONFIG_GLOBAL=str(TMP / "home/.gitconfig"), GIT_CONFIG_NOSYSTEM="1",
    # The parent is listed too: a ceiling does not count when git starts in that very folder.
    GIT_CEILING_DIRECTORIES=f"{TMP}:{TMP.parent}",
    GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t",
    GIT_EDITOR="true", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
(TMP / "home/.gitconfig").write_text("[init]\n defaultBranch = main\n[protocol \"file\"]\n allow = always\n")


def run(cwd, *args, env=None, check=True):
    assert TMP in Path(cwd).resolve().parents, f"outside the sandbox: {cwd}"
    r = subprocess.run(["git", *map(str, args)], cwd=cwd, capture_output=True, env={**os.environ, **(env or {})})
    if check and r.returncode:
        raise SystemExit(f"git {args} in {cwd}: {r.stderr.decode()}")
    return r


def git(cwd, *args, **kw):
    return run(cwd, *args, **kw).stdout.decode().strip()


def commit(d, name="a.txt", text="x\n"):
    (d / name).write_text(text)
    git(d, "add", "-A"); git(d, "commit", "-qm", "c")


def repo(name, branch="main"):
    d = TMP / name
    d.mkdir(parents=True)
    git(d, "init", "-q", "-b", branch); commit(d)
    return d


def worktrees(d):
    out = run(d, "worktree", "list", "--porcelain", "-z").stdout.decode("utf-8", "surrogateescape")
    # One NUL ends a line, an empty line ends a worktree.
    return [dict((l.split(" ", 1) + [""])[:2] for l in rec.split("\0")) for rec in out.split("\0\0") if rec]


def status(d):
    parts = run(d, "--no-optional-locks", "status", "--porcelain=v2", "-z", "--branch", "--untracked-files=all", "--ignored=matching").stdout.decode("utf-8", "surrogateescape").split("\0")
    head, files, i = {}, {}, 0
    while i < len(parts) - 1:
        p = parts[i]
        if p[0] == "#":
            k, v = p[2:].split(" ", 1); head[k] = v
        elif p[0] in "?!":
            files[p[2:]] = p[0]
        elif p[0] == "2":
            # A rename is one entry with a second path after its own NUL.
            files[p.split(" ", 9)[9]] = "renamed from " + repr(parts[i + 1]); i += 1
        else:
            files[p.split(" ", 10 if p[0] == "u" else 8)[-1]] = p.split(" ")[1]
        i += 1
    return head, files


def row(case, right, said):
    print(f"| {case} | {'right' if right else '**WRONG**'} | {said} |".replace(str(TMP), "TMP"), flush=True)


def names():
    d = repo("names")
    odd = ["with space", "new\nline", "tab\there", 'quo"te', "back\\slash", "caf" + chr(0xE9) + " composed", "cafe" + chr(0x301) + " split",
           "日本", " lead and trail ", "-dash", "arrow -> x", "worktree x"]
    for i, n in enumerate(odd):
        git(d, "worktree", "add", "-q", "-b", f"b{i}", TMP / "wts" / n)
    want = {str(TMP / "wts" / n) for n in odd}
    got = {w["worktree"] for w in worktrees(d)[1:]}
    row("12 odd worktree folders, list -z", got == want, f"missing {want - got or 'none'}, extra {got - want or 'none'}")
    lines = {l[9:] for l in git(d, "worktree", "list", "--porcelain").splitlines() if l.startswith("worktree ")}
    row("same, list without -z", want <= lines, f"{len(want - lines)} not found: {want - lines}")
    f = repo("files")
    (f / ".gitignore").write_text("*.ign\n"); commit(f, "old name", "a\nb\nc\nd\n")
    for n in odd:
        (f / n).write_text(n)
        (f / (n + ".ign")).write_text(n)
    git(f, "mv", "old name", "new\nname")
    got = status(f)[1]
    want = {n: "?" for n in odd} | {n + ".ign": "!" for n in odd} | {"new\nname": "renamed from 'old name'"}
    row("odd file names and a rename, status v2 -z", got == want, f"differences: {set(got.items()) ^ set(want.items()) or 'none'}")
    git(d, "branch", "ü/日本"); git(d, "worktree", "add", "-q", TMP / "ub", "ü/日本")
    row("unicode branch name", any(w.get("branch") == "refs/heads/ü/日本" for w in worktrees(d)), "plain UTF-8, not quoted")


def states():
    d = repo("states")
    st = TMP / "st"
    for n in ["detached", "locked", "missing", "missing-locked", "replaced-by-folder", "replaced-by-clone", "moved", "rebasing", "unborn"]:
        git(d, "worktree", "add", "-q", "-b", n, st / n)
    by = lambda n: next(w for w in worktrees(d) if w["worktree"] == str(st / n))
    git(st / "detached", "checkout", "-q", "--detach")
    row("detached", "detached" in by("detached") and "branch" not in by("detached"), list(by("detached")))
    git(d, "worktree", "lock", "--reason", "two\nlines", st / "locked"); git(d, "worktree", "lock", st / "missing-locked")
    row("locked, reason with a newline", by("locked")["locked"] == "two\nlines", repr(by("locked")["locked"]))
    shutil.rmtree(st / "missing"); shutil.rmtree(st / "missing-locked")
    row("folder deleted", "prunable" in by("missing"), by("missing").get("prunable", "no prunable line"))
    row("folder deleted, locked", "prunable" in by("missing-locked"), "keys: " + ", ".join(by("missing-locked")))
    shutil.rmtree(st / "replaced-by-folder"); (st / "replaced-by-folder").mkdir()
    row("folder replaced by a plain one", "prunable" in by("replaced-by-folder"), by("replaced-by-folder").get("prunable", "no prunable line"))
    r = run(st / "replaced-by-folder", "status", check=False)
    row("git status in that plain folder", r.returncode != 0, f"exit {r.returncode}, {r.stderr.decode().strip()}")
    shutil.rmtree(st / "replaced-by-clone"); git(d, "clone", "-q", d, st / "replaced-by-clone")
    row("folder replaced by another repository", "prunable" in by("replaced-by-clone"), by("replaced-by-clone").get("prunable", "no prunable line, looks healthy"))
    common = lambda x: git(x, "rev-parse", "--path-format=absolute", "--git-common-dir")
    row("same, asked with rev-parse --git-common-dir", common(st / "replaced-by-clone") != common(d), "the common folder differs, so it can be told")
    inside = d / ".wt/inside"
    git(d, "worktree", "add", "-q", "-b", "inside", inside); shutil.rmtree(inside); inside.mkdir()
    r = run(inside, "status", "--porcelain", check=False)
    row("git status in a plain folder that replaced a worktree inside the main checkout", r.returncode != 0, f"exit {r.returncode}, it answers for the main checkout")
    row("same, asked with rev-parse --git-common-dir", common(inside) != common(d), "the common folder is the same, so it can not be told")
    ours = lambda x: git(x, "rev-parse", "--absolute-git-dir").startswith(common(d) + "/worktrees/")
    row("rev-parse --absolute-git-dir is under COMMON/worktrees/", ours(st / "locked") and not ours(inside) and not ours(st / "replaced-by-clone"),
        "true for a real worktree, false for both replacements")
    r = run(d, "worktree", "remove", st / "replaced-by-clone", check=False)
    row("git worktree remove on it", (st / "replaced-by-clone").exists(), f"exit {r.returncode}, {r.stderr.decode().strip()}")
    (st / "moved").rename(st / "moved2")
    row("folder moved by hand", "prunable" in by("moved"), by("moved").get("prunable", "no prunable line"))
    commit(st / "rebasing", "a.txt", "r\n"); git(st / "rebasing", "rebase", "-q", "-f", "--exec", "false", "HEAD~1", check=False)
    row("rebase stopped halfway shows its branch", "branch" in by("rebasing"), f"list: {list(by('rebasing'))}, status: {status(st / 'rebasing')[0]['branch.head']}")
    git(st / "unborn", "checkout", "-q", "--orphan", "empty")
    row("branch with no commit yet", by("unborn").get("branch") == "refs/heads/empty", f"HEAD {by('unborn')['HEAD'][:12]}, status oid {status(st / 'unborn')[0]['branch.oid']}")
    b = TMP / "bare.git"
    git(d, "clone", "-q", "--bare", d, b); git(b, "worktree", "add", "-q", TMP / "from-bare", "main")
    row("bare repository", "bare" in worktrees(b)[0] and len(worktrees(b)) == 2, f"first entry: {worktrees(b)[0]}")
    s = TMP / "sep"
    git(d, "clone", "-q", "--separate-git-dir", TMP / "sep.git", d, s)
    row("git folder kept elsewhere, first entry is the checkout", worktrees(s)[0]["worktree"] == str(s), worktrees(s)[0]["worktree"])
    sup = repo("super"); git(sup, "submodule", "-q", "add", str(d), "sub")
    row("submodule, first entry is the checkout", worktrees(sup / "sub")[0]["worktree"] == str(sup / "sub"), worktrees(sup / "sub")[0]["worktree"])
    link = TMP / "link"; link.symlink_to(d)
    row("asked through a symlink", worktrees(link)[0]["worktree"] == str(d), worktrees(link)[0]["worktree"])


def counts():
    d = repo("counts")
    c = TMP / "c"
    git(d, "clone", "-q", d, c)
    git(c, "checkout", "-q", "-b", "feat")
    commit(c, "1"); commit(c, "2"); git(c, "checkout", "-q", "main"); commit(c, "3")
    n = git(c, "rev-list", "--count", "--left-right", "main...feat").split()
    row("behind 1, ahead 2", n == ["1", "2"], n)
    git(c, "checkout", "-q", "feat")
    row("no upstream", "branch.ab" not in status(c)[0], "status has no branch.ab line, so it must not be read as 0 and 0")
    git(c, "branch", "-q", "--set-upstream-to=origin/main"); git(c, "update-ref", "-d", "refs/remotes/origin/main")
    h = status(c)[0]
    row("upstream gone", "branch.upstream" in h and "branch.ab" not in h, f"upstream {h.get('branch.upstream')}, no branch.ab line")
    o = repo("ambiguous"); git(o, "branch", "feat"); commit(o, "1"); git(o, "tag", "feat")
    r = run(o, "rev-parse", "feat")
    row("a tag has the branch's name, asked by short name", r.stdout.decode().strip() == git(o, "rev-parse", "refs/heads/feat"), "git picks the tag, exit 0, " + (r.stderr.decode().strip() or "no warning"))


def find_main():
    def ask(d):
        head = run(d, "symbolic-ref", "--short", "refs/remotes/origin/HEAD", check=False).stdout.decode().strip()
        return head.removeprefix("origin/") or "nothing"
    o = repo("origin", "trunk"); git(o, "branch", "main")
    cl = TMP / "cl"
    git(o, "clone", "-q", o, cl)
    row("clone, main is called trunk, a branch main also exists", ask(cl) == "trunk", "origin/HEAD says " + ask(cl))
    a = repo("added", "trunk"); git(a, "remote", "add", "origin", o); git(a, "fetch", "-q")
    row("remote added by hand, then fetch", ask(a) == "trunk", "origin/HEAD says " + ask(a))
    git(o, "branch", "-m", "trunk", "develop"); git(cl, "fetch", "-q", "--prune")
    row("origin renames trunk to develop, then fetch --prune", ask(cl) == "develop", "origin/HEAD says " + ask(cl))
    ok = run(cl, "rev-parse", "-q", "--verify", "refs/remotes/origin/HEAD^{commit}", check=False).returncode
    row("that stale answer can be seen", ok != 0, f"rev-parse --verify exits {ok}")
    git(o, "branch", "trunk"); git(cl, "fetch", "-q")
    row("origin still has trunk, but develop is its main", ask(cl) == "develop", "origin/HEAD says " + ask(cl))
    git(cl, "remote", "set-head", "origin", "--auto")
    row("same, after git remote set-head origin --auto", ask(cl) == "develop", "origin/HEAD says " + ask(cl))
    n = repo("no-remote", "trunk")
    row("no remote", ask(n) == "trunk", f"origin/HEAD says {ask(n)}; the main checkout is on {worktrees(n)[0]['branch']}")
    git(n, "checkout", "-q", "-b", "work")
    row("no remote, main checkout on a work branch", worktrees(n)[0]["branch"] == "refs/heads/trunk", f"the main checkout is on {worktrees(n)[0]['branch']}; init.defaultBranch says {git(n, 'config', 'init.defaultBranch')}")


try:
    print("| Case | git is | What it said |\n|---|---|---|")
    names(); states(); counts(); find_main()
finally:
    shutil.rmtree(TMP, ignore_errors=True)
