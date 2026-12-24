#!/usr/bin/env python3
"""Spike 2: which question to git tells that the work of a branch is in main."""
import os, shutil, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
TMP = ROOT / "tmp" / "finished"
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



def commit(d, name, text, msg=None):
    (d / name).write_text(text)
    git(d, "add", name)
    git(d, "commit", "-qm", msg or f"{name}: {text.strip()[-20:]}")
    return git(d, "rev-parse", "HEAD")


BASE = "".join(f"line {i}\n" for i in range(1, 21))


def edit(d, old, new, name="a.txt", msg=None):
    return commit(d, name, (d / name).read_text().replace(old, new), msg)


def fixture(name, work=2):
    repo = TMP / name.replace(" ", "-").replace(",", "")
    repo.mkdir()
    git(repo, "init", "-q")
    commit(repo, "a.txt", BASE)
    git(repo, "checkout", "-q", "-b", "feat")
    if work:
        edit(repo, "line 5\n", "line 5 feat\n")
    if work > 1:
        commit(repo, "f.txt", "feature\n")
    git(repo, "checkout", "-q", "main")
    return repo


def squash(r):
    git(r, "merge", "-q", "--squash", "feat"); git(r, "commit", "-qm", "squash"); return git(r, "rev-parse", "HEAD")


CASES = []


def case(name, truth, work=2):
    def add(f):
        CASES.append((name, truth, work, f))
    return add


# truth: is every change of the branch in main now, or was it landed there on purpose?
@case("merge commit", "yes")
def _(r): git(r, "merge", "-q", "--no-ff", "--no-edit", "feat")
@case("fast-forward", "yes")
def _(r): git(r, "merge", "-q", "--ff-only", "feat")
@case("squash", "yes")
def _(r): squash(r)
@case("squash, main moved on in another file", "yes")
def _(r): squash(r); commit(r, "z.txt", "z\n")
@case("squash, same lines changed again on main", "yes")
def _(r): squash(r); edit(r, "line 5 feat\n", "line 5 later\n")
@case("rebase merge, main had moved", "yes")
def _(r):
    commit(r, "z.txt", "z\n"); git(r, "cherry-pick", "main..feat")
@case("rebase merge, same lines changed again", "yes")
def _(r):
    commit(r, "z.txt", "z\n"); git(r, "cherry-pick", "main..feat"); edit(r, "line 5 feat\n", "line 5 later\n")
@case("one of two commits cherry-picked", "no")
def _(r): git(r, "cherry-pick", "feat~1")
@case("not merged", "no")
def _(r): commit(r, "z.txt", "z\n")
@case("squash, then more work on the branch", "no")
def _(r): squash(r); git(r, "checkout", "-q", "feat"); commit(r, "g.txt", "more\n"); git(r, "checkout", "-q", "main")
@case("squash, then reverted on main", "no")
def _(r): git(r, "revert", "--no-edit", squash(r))
@case("merge commit, then reverted on main", "no")
def _(r): git(r, "merge", "-q", "--no-ff", "--no-edit", "feat"); git(r, "revert", "--no-edit", "-m1", "HEAD")
@case("fast-forward, then reverted on main", "no")
def _(r): git(r, "merge", "-q", "--ff-only", "feat"); git(r, "revert", "--no-edit", "feat~2..feat")
@case("new branch, no commits", "no work", 0)
def _(r): pass
@case("new branch, no commits, main moved on", "no work", 0)
def _(r): commit(r, "z.txt", "z\n")
@case("only an empty commit", "no", 0)
def _(r): git(r, "checkout", "-q", "feat"); git(r, "commit", "-q", "--allow-empty", "-m", "note"); git(r, "checkout", "-q", "main")
@case("work and its own revert on the branch", "no")
def _(r): git(r, "checkout", "-q", "feat"); git(r, "revert", "--no-edit", "feat~2..feat"); git(r, "checkout", "-q", "main")
@case("same change made on main by someone else", "yes", 1)
def _(r): edit(r, "line 5\n", "line 5 feat\n", msg="other"); commit(r, "z.txt", "z\n")
@case("work on main under the same lines, conflict", "no", 1)
def _(r): edit(r, "line 5\n", "line 5 other\n")
@case("no shared history", "no")
def _(r): git(r, "checkout", "-q", "--orphan", "feat2"); commit(r, "a.txt", "alone\n"); git(r, "branch", "-qM", "feat"); git(r, "checkout", "-q", "main")
@case("branch only deletes lines main also deleted", "yes", 0)
def _(r):
    git(r, "checkout", "-q", "feat"); edit(r, "line 5\n", "", msg="feat"); git(r, "checkout", "-q", "main"); edit(r, "line 5\n", "", msg="other"); commit(r, "z.txt", "z\n")
@case("main reset back after the merge", "no")
def _(r): git(r, "merge", "-q", "--no-ff", "--no-edit", "feat"); git(r, "reset", "-q", "--hard", "HEAD~")
@case("squash took only part of the branch", "no")
def _(r): squash(r); git(r, "rm", "-q", "f.txt"); git(r, "commit", "-qm", "drop f"); commit(r, "z.txt", "z\n")

@case("merge commit, same lines changed again", "yes")
def _(r): git(r, "merge", "-q", "--no-ff", "--no-edit", "feat"); edit(r, "line 5 feat\n", "line 5 later\n")
@case("merge commit, reverted, same lines changed again", "no")
def _(r): git(r, "merge", "-q", "--no-ff", "--no-edit", "feat"); git(r, "revert", "--no-edit", "-m1", "HEAD"); edit(r, "line 5\n", "line 5 later\n")
@case("merge commit, only one file reverted", "no")
def _(r): git(r, "merge", "-q", "--no-ff", "--no-edit", "feat"); git(r, "rm", "-q", "f.txt"); git(r, "commit", "-qm", "drop f")
@case("rebase merge, then reverted on main", "no")
def _(r): commit(r, "z.txt", "z\n"); git(r, "cherry-pick", "main..feat"); git(r, "revert", "--no-edit", "HEAD~2..HEAD")
@case("new branch, no commits, fast-forwarded to a later main", "no work", 0)
def _(r): commit(r, "z.txt", "z\n"); git(r, "checkout", "-q", "feat"); git(r, "merge", "-q", "--ff-only", "main"); git(r, "checkout", "-q", "main")
@case("main merged into the branch, then squash", "yes")
def _(r):
    commit(r, "z.txt", "z\n"); git(r, "checkout", "-q", "feat"); git(r, "merge", "-q", "--no-edit", "main"); git(r, "checkout", "-q", "main"); squash(r)
@case("branch rebased on main, then fast-forward", "yes")
def _(r):
    commit(r, "z.txt", "z\n"); git(r, "checkout", "-q", "feat"); git(r, "rebase", "-q", "main"); git(r, "checkout", "-q", "main"); git(r, "merge", "-q", "--ff-only", "feat")
@case("made from an unmerged branch, only its own commit picked", "no", 0)
def _(r):
    git(r, "checkout", "-q", "-b", "parent"); edit(r, "line 5\n", "line 5 parent\n"); git(r, "branch", "-qD", "feat"); git(r, "checkout", "-q", "-b", "feat")
    commit(r, "own.txt", "own\n"); git(r, "branch", "-qD", "parent"); git(r, "checkout", "-q", "main"); git(r, "cherry-pick", "feat")
@case("merge driver that always keeps main's side", "no", 1)
def _(r):
    git(r, "config", "merge.ours.driver", "true"); (r / ".git/info/attributes").write_text("a.txt merge=ours\n"); edit(r, "line 15\n", "line 15 main\n")


def yes(b):
    return "yes" if b else "no"


def merge_tree(r, main, branch, env=None, start=None):
    # A merge driver from the settings can answer "keep main" and hide missing work. One that fails gives a conflict instead.
    names = run(r, "config", "-z", "--name-only", "--get-regexp", r"^merge\..*\.driver$", check=False).stdout.decode().split("\0")
    off = [x for n in names if n for x in ("-c", n + "=false")]
    m = run(r, *off, "merge-tree", "--write-tree", "--no-messages", *([f"--merge-base={start}"] if start else []), main, branch, env=env, check=False)
    if m.returncode:
        return "conflict" if m.returncode == 1 else "error"
    return "yes" if m.stdout.decode().strip() == git(r, "rev-parse", main + "^{tree}") else "no"


def reflog(r, branch):
    return [l.split(" ", 1) for l in git(r, "reflog", "show", "--format=%H %gs", f"refs/heads/{branch}", check=False).splitlines()]


def from_start(r, main, branch):
    # Ask again from the commit where the branch was made. After a merge, git's own merge base is the branch itself, so a revert on main is invisible to it.
    log = reflog(r, branch)
    if not log or not log[-1][1].startswith("branch: Created from"):
        return "no start"
    start = log[-1][0]
    if git(r, "rev-parse", start + "^{tree}") == git(r, "rev-parse", branch + "^{tree}"):
        return "no change"
    return merge_tree(r, main, branch, start=start)


def own_commits(r, branch):
    return yes(any(s.startswith("commit") for _, s in reflog(r, branch)))


def landed_patch_id(r, main, branch):
    # The branch's whole diff as one patch, looked for among the commits main gained.
    base = run(r, "merge-base", main, branch, check=False).stdout.decode().strip()
    if not base:
        return "error"
    def ids(diff):
        out = subprocess.run(["git", "patch-id", "--stable"], cwd=r, input=diff, capture_output=True).stdout.decode()
        return {l.split()[0] for l in out.splitlines()}
    want = ids(run(r, "diff", base, branch).stdout)
    return yes(want and want <= ids(run(r, "log", "-p", "--no-merges", f"{base}..{main}").stdout))


def answers(r, main="main", branch="feat"):
    merged = branch in git(r, "branch", "--merged", main, "--format=%(refname:short)").split()
    mt = merge_tree(r, main, branch)
    ch = run(r, "cherry", main, branch, check=False)
    lines = ch.stdout.decode().split("\n") if ch.returncode == 0 else ["error"]
    plus = [l for l in lines if l and l[0] != "-"]
    cherry = "error" if ch.returncode else "nothing listed" if not any(lines) else "all in" if not plus else f"{len(plus)} missing"
    return merged, mt, cherry, landed_patch_id(r, main, branch), from_start(r, main, branch), own_commits(r, branch)


def rule(merged, mt, cherry, patch, start, own):
    return mt == "yes" and start == "yes" and own == "yes"


def main():
    print("| Case | Is the work in main? | branch --merged | merge-tree equals main | git cherry | whole diff as one patch | merge-tree from the branch's start | commits in the reflog | our rule | |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for name, truth, work, f in CASES:
        r = fixture(name, work)
        f(r)
        a = answers(r)
        said = rule(*a)
        mark = "FALSE POSITIVE" if said and truth != "yes" else "missed" if not said and truth == "yes" else "right"
        print("|", " | ".join([name, truth, yes(a[0]), *a[1:], "finished" if said else "not finished", mark]), "|", flush=True)

    print("\nWhich main: the branch is merged on origin, local main is stale")
    r = fixture("origin")
    git(r, "clone", "-q", "--bare", r, TMP / "origin.git")
    git(r, "remote", "add", "origin", TMP / "origin.git")
    git(r, "clone", "-q", TMP / "origin.git", TMP / "other")
    git(TMP / "other", "merge", "-q", "--no-ff", "--no-edit", "origin/feat"); git(TMP / "other", "push", "-q")
    git(r, "fetch", "-q")
    for m in ["main", "origin/main"]:
        print(f"- {m}:", dict(zip(["merged", "merge-tree", "cherry", "patch", "from start", "own"], answers(r, m))))
    print("- main is ancestor of origin/main:", yes(run(r, "merge-base", "--is-ancestor", "main", "origin/main", check=False).returncode == 0))
    d = run(r, "branch", "-d", "feat", check=False)
    print("- git branch -d feat, no upstream:", d.returncode, d.stderr.decode().strip().splitlines()[0])
    git(r, "branch", "-q", "--set-upstream-to=origin/feat", "feat")
    edit(r, "line 9\n", "line 9 local\n")
    git(r, "checkout", "-q", "feat"); commit(r, "late.txt", "late\n"); git(r, "push", "-q", "origin", "feat"); git(r, "checkout", "-q", "main")
    d = run(r, "branch", "-d", "feat", check=False)
    print("- git branch -d of an unmerged branch that is only pushed to its upstream:", d.returncode, (d.stdout + d.stderr).decode().strip().splitlines()[0])

    print("\nThe reflog as a witness")
    for name, start, work in [("made from another branch", "feat", False), ("made, then main fast-forwarded into it", "main", "ff"),
                              ("made, then reset to a later main", "main", "reset"), ("made in a worktree with -b", "main", "wt"),
                              ("renamed after work", "main", "rename"), ("reflog deleted", "main", "noreflog"),
                              ("made by git switch -c from work committed detached", "main", "detached")]:
        r = fixture("reflog " + name.replace("'", ""))
        if work == "wt":
            git(r, "worktree", "add", "-q", "-b", "b", TMP / "reflog-wt", "main")
        elif work == "detached":
            git(r, "checkout", "-q", "--detach"); commit(r, "d.txt", "d\n"); git(r, "switch", "-qc", "b"); git(r, "checkout", "-q", "main"); git(r, "merge", "-q", "--ff-only", "b")
        else:
            git(r, "branch", "b", start)
        if work in ("ff", "reset"):
            commit(r, "z.txt", "z\n"); git(r, "checkout", "-q", "b")
            git(r, *(["merge", "-q", "--ff-only", "main"] if work == "ff" else ["reset", "-q", "--hard", "main"])); git(r, "checkout", "-q", "main")
        if work == "rename":
            git(r, "checkout", "-q", "b"); commit(r, "w.txt", "w\n"); git(r, "branch", "-m", "b2"); git(r, "branch", "-m", "b"); git(r, "checkout", "-q", "main")
        if work == "noreflog":
            (r / ".git/logs/refs/heads/b").unlink()
        print(f"- {name}: commits {own_commits(r, 'b')}, merge-tree {merge_tree(r, 'main', 'b')}, from start {from_start(r, 'main', 'b')}; reflog: "
              + " / ".join(git(r, "reflog", "show", "--format=%gs", "refs/heads/b", check=False).splitlines()))

    print("\nmerge-tree without writing into the repository")
    def objects(d):
        return {str(p.relative_to(d)) for p in d.rglob("*") if p.is_file()}
    for label in ["plain", "with a temporary object folder"]:
        r = fixture("objects " + label)
        edit(r, "line 15\n", "line 15 main\n")
        real, tmp = r / ".git/objects", TMP / "spare-objects"
        shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir()
        env = {"GIT_OBJECT_DIRECTORY": str(tmp), "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(real)} if "temporary" in label else {}
        before = objects(r / ".git")
        verdict = merge_tree(r, "main", "feat", env)
        new = len(objects(r / ".git") - before)
        squash(r)
        after = merge_tree(r, "main", "feat", env)
        print(f"- {label}: answer {verdict} before and {after} after a squash, new files in .git {new}, objects in the spare folder {len(objects(tmp))}")


try:
    main()
finally:
    shutil.rmtree(TMP, ignore_errors=True)
