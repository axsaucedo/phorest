#!/usr/bin/env python3
"""Spike 1: what `git worktree remove` deletes in silence, and which listing sees it first."""
import os, shutil, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
TMP = ROOT / "tmp" / "git-deletes"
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


def write(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def commit(d, name, text="x\n"):
    write(d / name, text)
    git(d, "add", "-f", name)
    git(d, "commit", "-qm", f"add {name}")
    return git(d, "rev-parse", "HEAD")


def fixture(name):
    repo = TMP / name / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    write(repo / ".gitignore", ".env\nlogs/\n")
    write(repo / "b.txt", "base\n")
    git(repo, "add", ".")
    commit(repo, "a.txt", "one\ntwo\n")
    wt = TMP / name / "wt"
    git(repo, "worktree", "add", "-q", wt, "-b", "feat")
    return repo, wt


# Listing A: one status call that overrides every user setting that can hide a file.
STATUS = ["--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "core.fileMode=true", "-c", "core.trustctime=true",
          "-c", "core.checkStat=default", "status", "--porcelain=v2", "-z", "--untracked-files=all",
          "--ignored=matching", "--ignore-submodules=none"]


def status(wt, env=None):
    out = git(wt, *STATUS, env=env).split("\0")
    return [e for e in out if e]


def flagged(wt):
    # Lower case means assume-unchanged, S means skip-worktree.
    out = git(wt, "ls-files", "-v", "-z").split("\0")
    return [e for e in out if e and (e[0].islower() or e[0] == "S")]


def fresh_index(wt):
    # Listing C: the same status against a new index made from HEAD. A new index has no flags to hide behind.
    idx = {"GIT_INDEX_FILE": str(wt.parent / "fresh-index")}
    git(wt, "read-tree", "HEAD", env=idx)
    return status(wt, env=idx)


CASES = {}


def case(f):
    CASES[f.__name__] = f
    return f


# Each case returns what we would lose: a file in the worktree, or a commit.
@case
def clean(repo, wt): return None
@case
def modified(repo, wt): write(wt / "a.txt", "edit\n"); return "a.txt"
@case
def staged(repo, wt): write(wt / "n.txt", "new\n"); git(wt, "add", "n.txt"); return "n.txt"
@case
def staged_then_file_put_back(repo, wt):
    write(wt / "a.txt", "only in index\n"); git(wt, "add", "a.txt"); write(wt / "a.txt", "one\ntwo\n"); return "a.txt"
@case
def untracked(repo, wt): write(wt / "u.txt", "u\n"); return "u.txt"
@case
def untracked_with_showUntrackedFiles_no(repo, wt):
    git(repo, "config", "status.showUntrackedFiles", "no"); write(wt / "u.txt", "u\n"); return "u.txt"
@case
def ignored_file(repo, wt): write(wt / ".env", "KEY=1\n"); return ".env"
@case
def ignored_folder(repo, wt): write(wt / "logs/run.log", "data\n"); return "logs/run.log"
@case
def ignored_by_info_exclude(repo, wt):
    write(repo / ".git/info/exclude", "notes.md\n"); write(wt / "notes.md", "n\n"); return "notes.md"
@case
def tracked_edit_inside_ignored_folder(repo, wt):
    commit(wt, "logs/kept.log"); write(wt / "logs/kept.log", "edit\n"); return "logs/kept.log"
@case
def skip_worktree_edit(repo, wt):
    git(wt, "update-index", "--skip-worktree", "a.txt"); write(wt / "a.txt", "hidden\n"); return "a.txt"
@case
def assume_unchanged_edit(repo, wt):
    git(wt, "update-index", "--assume-unchanged", "a.txt"); write(wt / "a.txt", "hidden\n"); return "a.txt"
@case
def sparse_checkout_clean(repo, wt):
    commit(wt, "dir/x.txt"); commit(wt, "other/y.txt"); git(wt, "sparse-checkout", "set", "dir"); return None
@case
def sparse_checkout_edit_outside(repo, wt):
    sparse_checkout_clean(repo, wt); write(wt / "other/y.txt", "hidden\n"); return "other/y.txt"
@case
def mode_change_with_fileMode_false(repo, wt):
    git(repo, "config", "core.fileMode", "false"); (wt / "a.txt").chmod(0o755); return "a.txt"
@case
def same_size_and_time_with_weak_stat(repo, wt):
    git(repo, "config", "core.trustctime", "false"); git(repo, "config", "core.checkStat", "minimal")
    # An old time, because git re-reads a file that is as new as the index. The pause gives the edit another change time in whole seconds.
    os.utime(wt / "a.txt", (10**9, 10**9)); git(wt, "status"); time.sleep(1.1)
    write(wt / "a.txt", "ONE\nTWO\n"); os.utime(wt / "a.txt", (10**9, 10**9))
    return "a.txt"
@case
def edit_hidden_by_a_clean_filter(repo, wt):
    git(repo, "config", "filter.nosecret.clean", "sed /SECRET/d"); write(repo / ".git/info/attributes", "a.txt filter=nosecret\n")
    write(wt / "a.txt", "one\ntwo\nSECRET=1\n"); git(wt, "add", "a.txt"); return "a.txt"
@case
def empty_folder(repo, wt): (wt / "empty").mkdir(); return "empty"
@case
def stash(repo, wt): write(wt / "a.txt", "s\n"); git(wt, "stash", "-q"); return ("commit", git(wt, "rev-parse", "stash@{0}"))
@case
def branch_commits(repo, wt): return ("commit", commit(wt, "c.txt"))
@case
def detached_commits(repo, wt): git(wt, "checkout", "-q", "--detach"); return ("commit", commit(wt, "c.txt"))
@case
def commit_reset_away(repo, wt): c = commit(wt, "c.txt"); git(wt, "reset", "-q", "--hard", "HEAD~"); return ("commit", c)
@case
def own_ref_refs_worktree(repo, wt):
    git(wt, "checkout", "-q", "--detach"); c = commit(wt, "c.txt"); git(wt, "update-ref", "refs/worktree/keep", c); git(wt, "reset", "-q", "--hard", "HEAD~"); return ("commit", c)
@case
def rebase_stopped_and_clean(repo, wt):
    commit(wt, "c.txt"); commit(wt, "d.txt"); git(wt, "rebase", "-q", "-f", "--exec", "false", "HEAD~2", check=False)
    return ("commit", commit(wt, "made-in-the-rebase.txt"))
@case
def rebase_with_conflict(repo, wt):
    commit(wt, "a.txt", "feat\n"); commit(repo, "a.txt", "main\n"); git(wt, "rebase", "-q", "main", check=False); return "a.txt"
@case
def submodule_clean(repo, wt, edit=False):
    sub = repo.parent / "sub"; sub.mkdir(); git(sub, "init", "-q"); commit(sub, "s.txt")
    git(wt, "submodule", "-q", "add", str(sub), "sub"); git(wt, "commit", "-qm", "sub")
    return ("submodule commit", commit(wt / "sub", "more.txt")) if edit else None
@case
def submodule_commit_with_ignore_all(repo, wt):
    git(repo, "config", "submodule.sub.ignore", "all"); git(repo, "config", "diff.ignoreSubmodules", "all")
    return submodule_clean(repo, wt, True)
@case
def nested_repo(repo, wt): (wt / "nest").mkdir(); git(wt / "nest", "init", "-q"); commit(wt / "nest", "n.txt"); return "nest/n.txt"
@case
def nested_repo_in_ignored_folder(repo, wt):
    (wt / "logs/nest").mkdir(parents=True); git(wt / "logs/nest", "init", "-q"); commit(wt / "logs/nest", "n.txt"); return "logs/nest/n.txt"
@case
def nested_worktree(repo, wt): git(repo, "worktree", "add", "-q", wt / "in", "-b", "in"); write(wt / "in/u.txt", "u\n"); return "in/u.txt"
@case
def nested_worktree_in_ignored_folder(repo, wt):
    git(repo, "worktree", "add", "-q", wt / "logs/in", "-b", "in"); write(wt / "logs/in/u.txt", "u\n"); return "logs/in/u.txt"
@case
def locked(repo, wt): git(repo, "worktree", "lock", wt); return None
@case
def locked_with_ignored_file(repo, wt): git(repo, "worktree", "lock", wt); write(wt / ".env", "K\n"); return ".env"


def fate(repo, wt, prize):
    if prize is None:
        return "nothing to lose"
    if isinstance(prize, str):
        return "file gone" if not (wt / prize).exists() else "file kept"
    sha = prize[1]
    if run(repo, "cat-file", "-e", sha, check=False).returncode:
        return "commit gone"
    # What gc would keep: refs, plus the reflogs that are left.
    kept = lambda: sha in git(repo, "rev-list", "--all", "--reflog").split()
    if not kept():
        return "commit unreachable, a gc deletes it"
    git(repo, "branch", "-D", "feat", check=False)
    return "commit kept" if kept() else "commit kept until the branch is deleted"


def own_commits(wt):
    # Listing D: commits that only this worktree's private refs hold.
    return git(wt, "rev-list", "--count", "HEAD", "--glob=refs/worktree", "--glob=refs/bisect", "--not", "--branches", "--tags", "--remotes")


def short(items, wt):
    tidy = [i.split(" ")[0] + " " + (i.split(" ")[1] + " " if i[0] in "12u" else "") + i.split(" ")[-1] for i in items]
    return ", ".join(tidy) or "-"


def main():
    print("| Case | git worktree remove | What is lost | with --force | A: status | flags: ls-files -v | C: status on a fresh index | D: own commits |")
    print("|---|---|---|---|---|---|---|---|")
    for name, setup in CASES.items():
        repo, wt = fixture(name)
        prize = setup(repo, wt)
        a, f, c, d = status(wt), flagged(wt), fresh_index(wt), own_commits(wt)
        r = run(repo, "worktree", "remove", wt, check=False)
        plain = "**removed**" if r.returncode == 0 else "refused"
        lost, force = "-", "-"
        if r.returncode == 0:
            lost = fate(repo, wt, prize)
        else:
            f2 = run(repo, "worktree", "remove", "--force", wt, check=False)
            force = "removed, " + fate(repo, wt, prize) if f2.returncode == 0 else "refused"
        print("|", " | ".join([name.replace("_", " "), plain, lost, force, short(a, wt), ", ".join(f) or "-", short(c, wt), d]), "|", flush=True)

    print("\nCost, 5,000 tracked files and 20,000 ignored files, median of 5, load", os.getloadavg()[0])
    repo, wt = fixture("cost")
    for i in range(5000):
        write(wt / f"src/{i % 50}/{i}.txt", f"{i}\n" * 50)
    git(wt, "add", "."); git(wt, "commit", "-qm", "many")
    for i in range(20000):
        write(wt / f"logs/{i % 200}/{i}.log", "x\n")
    time.sleep(1.1); git(wt, "status")
    trad = [x.replace("--ignored=matching", "--ignored=traditional") for x in STATUS]
    for label, fn in {
        "git status --porcelain": lambda: git(wt, "--no-optional-locks", "status", "--porcelain"),
        "A, --ignored=matching": lambda: status(wt),
        "A, --ignored=traditional": lambda: git(wt, *trad),
        "ls-files -v": lambda: flagged(wt),
        "C, fresh index": lambda: fresh_index(wt),
    }.items():
        t = []
        for _ in range(5):
            s = time.time(); fn(); t.append(time.time() - s)
        print(f"- {label}: {sorted(t)[2] * 1000:.0f} ms")
    print("- entries with matching:", len(status(wt)), "with traditional:", len(git(wt, *trad).split("\0")) - 1)


try:
    main()
finally:
    shutil.rmtree(TMP, ignore_errors=True)
