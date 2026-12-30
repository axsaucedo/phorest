"""Phase 1: what list, go, diff and shell say, against git asked in another way than phorest asks it."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import lib
from lib import answer, check, commit, executable, git, kinds, listed, place, repo, same, worktree, write, phorest


# What is listed


@check("live", "every linked worktree of every repository is listed, with its branch and commit")
def lists_all():
    p = place("lists_all")
    want = {}
    for name in ("one", "deep/er/two", "empty"):
        r = repo(p / name)
        for w in ("a", "b/c") if name != "empty" else ():
            path = worktree(r, w)
            head = commit(path, "f.txt", w)
            want[str(path)] = (str(r), git(path, "symbolic-ref", "--short", "HEAD"), head, False)
    same({k: (w["repo"], w["branch"], w["head"], w["main_checkout"]) for k, w in listed(p).items()}, want)
    mains = {str(p / n): (str(p / n), "main", git(p / n, "rev-parse", "HEAD"), True) for n in ("one", "deep/er/two", "empty")}
    got = listed(p, "--all")
    same({k: (w["repo"], w["branch"], w["head"], w["main_checkout"]) for k, w in got.items()}, want | mains, "--all")


@check("rule", "the name is the path below .github/worktrees, else the folder's name, else the repository's")
def names():
    p = place("names")
    r = repo(p / "r")
    worktree(r, "x", "-b", "feat/x", at=r / ".github/worktrees/feat/x")
    worktree(r, "y", at=p / "out/y dir")
    same({w["name"] for w in listed(p, "--all").values()}, {"feat/x", "y dir", "r"})


@check("live", "odd folder and branch names come out as the file system has them")
def odd_names():
    p = place("odd_names")
    r = repo(p / "r")
    odd = ["with space", "new\nline", "tab\there", 'quo"te', "back\\slash", "caf" + chr(0xE9), "cafe" + chr(0x301) + " split",
           "日本", " lead and trail ", "-dash", "a:b", "$HOME", "end\n"]
    for i, n in enumerate(odd):
        worktree(r, n, "-b", f"b{i}", at=p / "w" / n)
    worktree(r, "u", "-b", "ü/日本", at=p / "u")
    on_disk = {str(p / "w" / n) for n in os.listdir(p / "w")}
    same(len(on_disk), len(odd))
    got = listed(p)
    same(set(got), on_disk | {str(p / "u")})
    same(got[str(p / "u")]["branch"], "ü/日本")
    same([b for w in got.values() for b in w["blockers"] if b["kind"] in ("missing", "unknown")] if "blockers" in got[str(p / "u")] else [], [])


@check("rule", "the walk skips links and known caches, stops at a repository, and takes several roots")
def walk():
    p, q, other = place("walk"), place("walk2"), place("walk3")
    r = repo(p / "r")
    out = worktree(r, "out", at=p / "out")  # holds a .git file, so it is no repository of its own
    worktree(repo(r / "inner"), "hidden")
    for cache in ("node_modules", "target", ".venv", "__pycache__"):
        worktree(repo(p / cache / "dep"), "hidden")
    worktree(repo(other / "linked"), "hidden")
    (p / "link").symlink_to(other / "linked")
    far = worktree(repo(q / "far"), "w")
    same(set(listed(p, env={"PHOREST_ROOT": f"{p}:{q}:{p}/nowhere:"})), {str(out), str(far)})


@check("rule", "an empty list says where it looked, on stderr, and not in --json, for one repository or when there is something to show")
def empty_list():
    p = place("empty_list")
    r = repo(p / "r")

    def said(*args):
        out = phorest(p, "list", *args)
        same(out.returncode, 0, out.stderr)
        return b"PHOREST_ROOT" in out.stderr, b"PHOREST_ROOT" in out.stdout

    same(said(), (True, False))
    same(said("--json"), (False, False))
    same(said("--repo", r), (False, False))
    worktree(r, "w")
    same(said(), (False, False))


@check("rule", "the repository of the current folder is added, also through a link into a subfolder")
def current_folder():
    p, q = place("current_folder"), place("current_folder2")
    r = repo(q / "r")
    w = worktree(r, "w")
    write(r / "sub/deep/f")
    (q / "link").symlink_to(r / "sub/deep")
    same(set(listed(p)), set())
    for cwd in (r, r / "sub/deep", w, q / "link"):
        same(set(listed(p, cwd=cwd)), {str(w)}, str(cwd))
    # The folder a shell stands in is known to it by the link, not by the real path.
    same(set(listed(p, cwd=q / "link", env={"PWD": str(q / "link")})), {str(w)}, "PWD is the link")
    same(set(listed(q, cwd=r)), {str(w)}, "not twice")


@check("live", "a bare repository is found from inside, and is no worktree itself")
def bare():
    p, q = place("bare"), place("bare2")
    git(p, "clone", "-q", "--bare", repo(q / "r"), p / "b.git")
    w = worktree(p / "b.git", "w", at=p / "w")
    same(set(listed(p, cwd=q)), set(), "only from inside")
    for cwd in (w, p / "b.git"):
        same({k: x["repo"] for k, x in listed(p, "--all", cwd=cwd).items()}, {str(w): str(p / "b.git")}, str(cwd))
    # The other usual shape: the git folder is called .git, and there is no checkout beside it.
    git(q, "clone", "-q", "--bare", q / "r", q / "side/.git")
    v = worktree(q / "side", "v", at=q / "side/v")
    same({k for k in listed(q, "--all")}, {str(v), str(q / "r")})


@check("live", "inside a submodule the list is that of the repository around it")
def submodule_cwd():
    p, q = place("submodule_cwd"), place("submodule_cwd2")
    r = repo(q / "r")
    git(r, "submodule", "-q", "add", repo(q / "lib"), "sub")
    git(r, "commit", "-qm", "sub")
    w = worktree(r, "w")
    same(git(r / "sub", "rev-parse", "--show-superproject-working-tree"), str(r))
    same(set(listed(p, cwd=r / "sub")), {str(w)})


@check("rule", "--repo takes any folder of one repository and shows only that one")
def one_repo():
    p = place("one_repo")
    r = repo(p / "r")
    w = worktree(r, "w")
    worktree(repo(p / "s"), "other")
    for at in (r, w, r / ".github"):
        same(set(listed(p, "--repo", at)), {str(w)}, str(at))
    same(set(listed(p, "--repo", "r")), {str(w)}, "relative")
    assert "error" in answer(p, "list", "--repo", p, code=1)


@check("live", "a broken repository does not hide the others, and a broken main checkout not its own worktrees")
def broken():
    p = place("broken")
    ok = worktree(repo(p / "ok"), "w")
    worktree(repo(p / "dead"), "w")
    shutil.rmtree(p / "dead/.git/objects")
    (p / "hollow/.git").mkdir(parents=True)
    write(p / "text/.git", "nonsense\n")
    hurt = repo(p / "hurt")
    w = worktree(hurt, "w")
    write(hurt / ".git/HEAD", "nonsense\n")
    assert git(hurt, "status", ok=False) == "" and git(w, "rev-parse", "HEAD")
    got = listed(p)
    assert str(ok) in got and str(w) in got, got
    r = phorest(p, "list")
    same(r.returncode, 0)
    assert b"dead" in r.stderr, "says which repository it could not read"


@check("live", "a worktree in a rebase or a bisect shows the branch it began on")
def operation_branch():
    p = place("operation_branch")
    r = repo(p / "r")
    a, b, c = (worktree(r, n) for n in ("re/base", "bi/sect", "apply"))
    for w in (a, b, c):
        commit(w, "1"), commit(w, "2")
    git(a, "rebase", "-q", "-f", "--exec", "false", "HEAD~1", ok=False)
    git(b, "bisect", "start", "HEAD", "HEAD~2")
    commit(r, "2", "other\n")
    git(c, "rebase", "-q", "--apply", "main", ok=False)
    for w in (a, b, c):
        same(git(w, "branch", "--show-current"), "", "git itself shows none")
    same({w["name"]: w["branch"] for w in listed(p).values()}, {"re/base": "re/base", "bi/sect": "bi/sect", "apply": "apply"})


@check("live", "a detached worktree has no branch, and a branch without a commit has no head")
def detached_unborn():
    p = place("detached_unborn")
    r = repo(p / "r")
    d, u = worktree(r, "d", "--detach"), worktree(r, "u")
    git(u, "checkout", "-q", "--orphan", "fresh")
    got = listed(p)
    same((got[str(d)]["branch"], got[str(d)]["head"]), (None, git(d, "rev-parse", "HEAD")))
    same((got[str(u)]["branch"], got[str(u)]["head"]), ("fresh", None))


@check("rule", "what lies in the trash is not listed")
def trash_hidden():
    p = place("trash_hidden")
    r = repo(p / "r")
    worktree(r, "gone", at=r / ".git/worktree-trash/1")
    git(r, "worktree", "lock", "--reason", "trash {}", r / ".git/worktree-trash/1")
    w = worktree(r, "w")
    same(set(listed(p)), {str(w)})


@check("rule", "GIT_DIR and the like in the caller's environment change nothing")
def caller_environment():
    p = place("caller_environment")
    w = worktree(repo(p / "r"), "w")
    write(w / "new")
    s = repo(p / "s")
    want = listed(p)
    same(set(want), {str(w)})
    bad = dict(GIT_DIR=str(s / ".git"), GIT_WORK_TREE=str(s), GIT_INDEX_FILE=str(s / "nothing"), GIT_COMMON_DIR=str(s / ".git"),
               GIT_OBJECT_DIRECTORY=str(s), GIT_NAMESPACE="x", GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.bare", GIT_CONFIG_VALUE_0="true")
    same(listed(p, env=bad), want)


@check("rule", "wrong usage exits with 2, and with --json says so in one document")
def usage():
    p = place("usage")
    for args in ([], ["nonsense"], ["list", "--nonsense"], ["list", "extra"], ["list", "--repo"], ["list", "--patch"]):
        r = phorest(p, *args)
        same((r.returncode, r.stdout), (2, b""), str(args))
        assert r.stderr
        assert set(answer(p, *args, code=2)) == {"error"}, args
    same(phorest(p, "--help").returncode, 0)


# Numbers


@check("live", "changed, untracked and ignored count what git finds, whatever the settings hide")
def counts():
    p = place("counts")
    r = repo(p / "r")
    w = worktree(r, "w")
    clean = worktree(r, "clean")
    write(w / "a.txt", "edited\n")
    write(w / "staged\nname"), git(w, "add", "staged\nname")
    git(w, "mv", "b.txt", "moved.txt")  # one entry, though two names
    write(w / "u1"), write(w / "new/u2"), write(w / "new/u3")  # three files, two of them in one folder
    write(w / ".env"), write(w / "logs/1"), write(w / "logs/2")  # one file and one folder
    git(r, "config", "status.showUntrackedFiles", "no")
    got = listed(p)
    # git's other words for the same files.
    names = lambda *a: [x for x in git(w, *a, "-z").split("\0") if x]
    want = [
        len(names("diff", "HEAD", "--name-only", "-M")),
        len(names("ls-files", "--others", "--exclude-standard")),
        len(names("ls-files", "--others", "--ignored", "--exclude-standard", "--directory")),
    ]
    same(want, [3, 3, 2], "the reference")
    same([got[str(w)][k] for k in ("changed", "untracked", "ignored")], want)
    same([got[str(clean)][k] for k in ("changed", "untracked", "ignored")], [0, 0, 0])


@check("rule", "a known cache is an ignored folder with one of four names, and nothing else is")
def caches():
    p = place("caches")
    r = repo(p / "r")
    write(r / ".git/info/exclude", "__pycache__/\n")
    cache, data = worktree(r, "cache"), worktree(r, "data")
    write(cache / "target/x"), write(cache / "sub/node_modules/y/z"), write(cache / "__pycache__/c")
    write(cache / "sub/.venv/.gitignore", "# made by venv\n*\n"), write(cache / "sub/.venv/bin/python"), write(cache / "sub/.venv/pyvenv.cfg")
    (data / "target").symlink_to(p)  # a link
    write(data / "sub/target", "a file\n")
    write(data / "logs/target/x")  # inside another ignored folder, which is what is named
    write(data / ".venv/bin/python")  # not ignored at all
    write(data / "cached/.gitignore", "*\n"), write(data / "cached/x")  # its own ignore file, but not a known name
    got = listed(p)
    same([got[str(cache)][k] for k in ("changed", "untracked", "ignored")], [0, 0, 0])
    same([got[str(data)][k] for k in ("changed", "untracked", "ignored")], [0, 1, 5])


@check("live", "committed is the time of the last commit, ahead and behind are counted against main")
def ahead_behind():
    p = place("ahead_behind")
    r = repo(p / "r")
    w, new, d, u = worktree(r, "w"), worktree(r, "new"), worktree(r, "d", "--detach"), worktree(r, "u")
    for i in range(3):
        write(w / "f", str(i)), git(w, "add", "f"), git(w, "commit", "-qm", "x", env={"GIT_COMMITTER_DATE": f"{1700000000 + i} +0900"})
    commit(r, "1"), commit(r, "2"), commit(d, "3")
    git(u, "checkout", "-q", "--orphan", "fresh")
    got = listed(p)
    log = lambda x: set(git(x, "log", "--format=%H").split())
    for x in (w, new, d):
        g = got[str(x)]
        same((g["ahead"], g["behind"]), (len(log(x) - log(r)), len(log(r) - log(x))), x.name)
        same(g["committed"], int(git(x, "cat-file", "commit", "HEAD").split("committer ")[1].split("\n")[0].split()[2]), x.name)
    same((got[str(w)]["ahead"], got[str(w)]["behind"], got[str(w)]["committed"]), (3, 2, 1700000002))
    same([got[str(u)][k] for k in ("ahead", "behind", "committed")], [None] * 3, "no commit yet")


def origin_of(p, r, name="origin.git"):
    git(p, "clone", "-q", "--bare", r, p / name)
    git(r, "remote", "add", "origin", p / name)
    git(r, "fetch", "-q")


@check("live", "main is what origin/HEAD names if that resolves, else main, else master, else unknown")
def which_main():
    p = place("which_main")
    want = {}

    def case(r, main):
        # main and the other candidate differ in length, so the count behind tells which one was asked.
        w = worktree(r, r.name, "-b", "feat", start=git(r, "rev-list", "--max-parents=0", main or "HEAD"))
        commit(w, "f1"), commit(w, "f2")
        want[str(w)] = (2, len(git(r, "log", "--format=%H", main).split()) - 1) if main else (None, None)

    src = repo(p / "src", "trunk")
    commit(src, "t")
    git(p, "clone", "-q", src, p / "cloned")
    git(p / "cloned", "checkout", "-q", "-b", "main", "HEAD~")
    for i in range(3):
        commit(p / "cloned", f"m{i}")
    case(p / "cloned", "refs/remotes/origin/trunk")

    r = repo(p / "stale")
    origin_of(p, r)
    git(r, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/away")
    commit(r, "m1")
    case(r, "refs/heads/main")

    r = repo(p / "old", "master")
    commit(r, "m1"), commit(r, "m2")
    case(r, "refs/heads/master")

    r = repo(p / "both")
    git(r, "branch", "master"), commit(r, "m1")
    case(r, "refs/heads/main")

    r = repo(p / "tagged")
    git(r, "tag", "main"), git(r, "tag", "feat"), commit(r, "m1")
    case(r, "refs/heads/main")

    case(repo(p / "none", "trunk"), None)
    same({k: (w["ahead"], w["behind"]) for k, w in listed(p).items()}, want)


@check("live", "of the local main and that of origin the one that is ahead is asked")
def main_ahead():
    p = place("main_ahead")
    r = repo(p / "r")
    w = worktree(r, "w")
    commit(r, "m1"), commit(r, "m2")
    origin_of(p, r)
    same(listed(p)[str(w)]["behind"], 2, "the same")
    git(r, "reset", "-q", "--hard", "HEAD~2")
    same(len(git(w, "log", "--format=%H", "HEAD..origin/main").split()), 2)
    same(listed(p)[str(w)]["behind"], 2, "local main lags")
    git(r, "reset", "-q", "--hard", "origin/main"), commit(r, "m3")
    same(listed(p)[str(w)]["behind"], 3, "origin lags")


# State


def edit(d, old, new, message="edit"):
    return commit(d, "a.txt", (d / "a.txt").read_text().replace(old, new), message)


HISTORIES = []


def history(state, name, work=2):
    """A repository with a branch feat of that many commits, made from main. The function goes on from there, on main."""

    def add(f):
        HISTORIES.append((state, name, work, f))
        return f

    return add


def on_feat(r, f):
    git(r, "checkout", "-q", "feat")
    f()
    git(r, "checkout", "-q", "main")


def squash(r):
    git(r, "merge", "-q", "--squash", "feat")
    git(r, "commit", "-qm", "squash")


def merge(r):
    git(r, "merge", "-q", "--no-ff", "--no-edit", "feat")


# The histories of spike 2. "Taken back" and "changed again" are where the simple questions to git go wrong.
@history("merged", "merge commit")
def _(r): merge(r)
@history("merged", "fast-forward")
def _(r): git(r, "merge", "-q", "--ff-only", "feat")
@history("squashed", "squash")
def _(r): squash(r)
@history("squashed", "squash, main moved on")
def _(r): squash(r), commit(r, "z.txt")
@history("open", "squash, same lines changed again")
def _(r): squash(r), edit(r, "line 5 feat\n", "line 5 later\n")
@history("squashed", "rebase merge")
def _(r): commit(r, "z.txt"), git(r, "cherry-pick", "main..feat")
@history("open", "rebase merge, same lines changed again")
def _(r): commit(r, "z.txt"), git(r, "cherry-pick", "main..feat"), edit(r, "line 5 feat\n", "line 5 later\n")
@history("open", "one of two picked")
def _(r): git(r, "cherry-pick", "feat~1")
@history("open", "not merged")
def _(r): commit(r, "z.txt")
@history("open", "squash, then more work")
def _(r): squash(r), on_feat(r, lambda: commit(r, "g.txt"))
@history("open", "squash taken back")
def _(r): squash(r), git(r, "revert", "--no-edit", "HEAD")
@history("merged", "merge commit taken back")
def _(r): merge(r), git(r, "revert", "--no-edit", "-m1", "HEAD")
@history("merged", "fast-forward taken back")
def _(r): git(r, "merge", "-q", "--ff-only", "feat"), git(r, "revert", "--no-edit", "feat~2..feat")
@history("new", "new branch", 0)
def _(r): pass
@history("new", "new branch, main moved on", 0)
def _(r): commit(r, "z.txt")
@history("new", "new branch, moved to a later main", 0)
def _(r): commit(r, "z.txt"), on_feat(r, lambda: git(r, "merge", "-q", "--ff-only", "main"))
@history("open", "only an empty commit", 0)
def _(r): on_feat(r, lambda: git(r, "commit", "-q", "--allow-empty", "-m", "note"))
@history("open", "work taken back on the branch")
def _(r): on_feat(r, lambda: git(r, "revert", "--no-edit", "feat~2..feat"))
@history("squashed", "same change made on main", 1)
def _(r): edit(r, "line 5\n", "line 5 feat\n", "other"), commit(r, "z.txt")
@history("open", "conflict with main", 1)
def _(r): edit(r, "line 5\n", "line 5 other\n")
@history("open", "no shared history", 0)
def _(r): git(r, "checkout", "-q", "--orphan", "lone"), commit(r, "a.txt", "alone\n"), git(r, "branch", "-qM", "feat"), git(r, "checkout", "-q", "main")
@history("squashed", "both only delete", 0)
def _(r): on_feat(r, lambda: edit(r, "line 5\n", "")), edit(r, "line 5\n", "", "other"), commit(r, "z.txt")
@history("open", "main reset after the merge")
def _(r): merge(r), git(r, "reset", "-q", "--hard", "HEAD~")
@history("open", "squash took a part")
def _(r): squash(r), git(r, "rm", "-q", "f.txt"), git(r, "commit", "-qm", "drop"), commit(r, "z.txt")
@history("merged", "merge commit, same lines changed again")
def _(r): merge(r), edit(r, "line 5 feat\n", "line 5 later\n")
@history("open", "rebase merge taken back")
def _(r): commit(r, "z.txt"), git(r, "cherry-pick", "main..feat"), git(r, "revert", "--no-edit", "HEAD~2..HEAD")
@history("squashed", "main merged into the branch, then squash")
def _(r): commit(r, "z.txt"), on_feat(r, lambda: git(r, "merge", "-q", "--no-edit", "main")), squash(r)
@history("merged", "rebased, then fast-forward")
def _(r): commit(r, "z.txt"), on_feat(r, lambda: git(r, "rebase", "-q", "main")), git(r, "merge", "-q", "--ff-only", "feat")
@history("open", "made from unmerged work, only its own commit picked", 0)
def _(r):
    git(r, "checkout", "-q", "-b", "parent"), edit(r, "line 5\n", "line 5 parent\n"), git(r, "branch", "-qD", "feat")
    git(r, "checkout", "-q", "-b", "feat"), commit(r, "own.txt"), git(r, "branch", "-qD", "parent")
    git(r, "checkout", "-q", "main"), git(r, "cherry-pick", "feat")
@history("open", "a merge driver keeps main's side", 1)
def _(r):
    git(r, "config", "merge.ours.driver", "true"), write(r / ".git/info/attributes", "a.txt merge=ours\n"), edit(r, "line 15\n", "line 15 main\n")
@history("new", "made from a merged branch", 0)
def _(r):
    git(r, "checkout", "-q", "-b", "parent"), commit(r, "p.txt"), git(r, "checkout", "-q", "main"), git(r, "merge", "-q", "--no-ff", "--no-edit", "parent")
    git(r, "branch", "-qD", "feat"), git(r, "branch", "feat", "parent")
@history("squashed", "renamed after the work")
def _(r): git(r, "branch", "-m", "feat", "x"), git(r, "branch", "-m", "x", "feat"), squash(r)
@history("open", "squash, but the reflog is gone")
def _(r): squash(r), (r / ".git/logs/refs/heads/feat").unlink()
@history("new", "merged, but the reflog is gone")
def _(r): merge(r), (r / ".git/logs/refs/heads/feat").unlink()


@check("live", "the state is right for every history of spike 2")
def histories():
    p = place("histories")
    base = {}
    for work in (0, 1, 2):
        r = base[work] = repo(p / f"base{work}")
        git(r, "checkout", "-q", "-b", "feat")
        if work:
            edit(r, "line 5\n", "line 5 feat\n")
        if work > 1:
            commit(r, "f.txt", "feature\n")
        git(r, "checkout", "-q", "main")
    want = {}
    for i, (state, name, work, f) in enumerate(HISTORIES):
        r = p / f"h{i:02} {name}"
        shutil.copytree(base[work], r)
        f(r)
        w = worktree(r, "w", "-q", start="feat")
        want[str(w)] = (name, state, state in ("merged", "squashed"))
        # The reference: a merged tip is among main's commits. For a squash main has the branch's text in every file it touched.
        tip, start = git(r, "rev-parse", "refs/heads/feat"), git(r, "rev-list", "--max-parents=0", "main")
        assert (tip in git(r, "log", "--format=%H", "main").split()) == (state in ("merged", "new")), name
        if state == "squashed":
            for f in git(r, "diff", "--name-only", start, tip).split():
                same(git(r, "show", f"main:{f}", ok=False), git(r, "show", f"{tip}:{f}", ok=False), name)
    got = {k: (want[k][0], w["state"], w["finished"]) for k, w in listed(p).items()}
    wrong = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
    assert not wrong, wrong


@check("live", "with a diverged main both must hold the work")
def diverged():
    p = place("diverged")
    r = repo(p / "r")
    ws = {n: worktree(r, n) for n in ("both", "here", "there", "mixed", "fresh")}
    for n, w in ws.items():
        n != "fresh" and commit(w, n)
    git(r, "merge", "-q", "--no-ff", "--no-edit", "both")
    origin_of(p, r)
    git(p, "clone", "-q", p / "origin.git", p / "far")
    git(p / "far", "fetch", "-q", r, "there", "mixed")
    git(p / "far", "merge", "-q", "--no-edit", "--no-ff", git(r, "rev-parse", "there"))
    git(p / "far", "merge", "-q", "--squash", git(r, "rev-parse", "mixed")), git(p / "far", "commit", "-qm", "squash")
    git(p / "far", "push", "-q")
    git(r, "merge", "-q", "--no-ff", "--no-edit", "here"), git(r, "merge", "-q", "--no-ff", "--no-edit", "mixed")
    git(r, "fetch", "-q")
    both = [set(git(r, "log", "--format=%H", m).split()) for m in ("main", "origin/main")]
    assert both[0] - both[1] and both[1] - both[0], "they have diverged"
    got = listed(p, "--repo", r)
    same({n: got[str(w)]["state"] for n, w in ws.items()},
         {"both": "merged", "here": "open", "there": "open", "mixed": "squashed", "fresh": "new"})
    # Once local main only lags behind, origin's answer is enough.
    git(r, "reset", "-q", "--hard", "HEAD~2")
    got = listed(p, "--repo", r)
    same({n: got[str(ws[n])]["state"] for n in ("here", "there", "mixed")}, {"here": "open", "there": "merged", "mixed": "squashed"})


@check("rule", "main, detached, unknown, and open while a rebase or a bisect runs")
def other_states():
    p = place("other_states")
    r = repo(p / "r")
    ws = {n: worktree(r, n) for n in ("rebase", "bisect", "unborn", "pick")}
    ws["detached"] = worktree(r, "detached", "--detach")
    for n in ("rebase", "bisect"):
        commit(ws[n], "1-" + n), commit(ws[n], "2-" + n)
        git(r, "merge", "-q", "--no-ff", "--no-edit", n)
    git(ws["rebase"], "rebase", "-q", "-f", "--exec", "false", "HEAD~1", ok=False)
    git(ws["bisect"], "bisect", "start", "HEAD", "HEAD~2")
    git(ws["unborn"], "checkout", "-q", "--orphan", "fresh")
    git(r, "checkout", "-q", "--detach")
    ws["main"] = worktree(r, "main", "-q", start="main")
    s = repo(p / "s", "trunk")
    u, d = worktree(s, "u"), worktree(s, "d", "--detach")
    got = {k: (w["state"], w["finished"]) for k, w in listed(p).items()}
    want = dict(rebase="open", bisect="open", unborn="new", pick="new", detached="detached", main="main")
    same(got, {str(ws[n]): (s, False) for n, s in want.items()} | {str(u): ("unknown", False), str(d): ("detached", False)})


# Reading writes nothing


def snapshot(d):
    """Every path below d with its kind, mode, time of change and content.

    Only the time of an object that is already there is left out. merge-tree sets it to now when its answer holds that
    object, also with a temporary object folder, and git has no switch for it. The content is compared.
    """
    out = {}
    for top, dirs, files in os.walk(d):
        for n in dirs + files + ["."]:
            f = os.path.join(top, n)
            s = os.lstat(f)
            body = os.readlink(f) if os.path.islink(f) else open(f, "rb").read() if os.path.isfile(f) else b""
            times = () if body and "/.git/objects/" in f else (s.st_mtime_ns, s.st_ctime_ns)
            out[f] = (s.st_mode, times, body)
    return out


@check("live", "no file changes in a repository that is only listed, and no temporary file stays")
def writes_nothing():
    p = place("writes_nothing")
    r = repo(p / "r")
    git(r, "submodule", "-q", "add", repo(p / "lib"), "sub"), git(r, "commit", "-qm", "sub")
    a, b, c = worktree(r, "a"), worktree(r, "b"), worktree(r, "c")
    commit(a, "f"), git(r, "merge", "-q", "--squash", "a"), git(r, "commit", "-qm", "squash")
    commit(r, "z"), commit(b, "z2")
    git(c, "submodule", "-q", "update", "--init"), write(c / "sub/new"), write(c / "a.txt", "edit\n")
    # Settings that make a plain status write, and an index that wants a refresh.
    git(r, "config", "core.untrackedCache", "true"), git(r, "config", "core.fsmonitor", "true")
    git(r, "config", "filter.lfs.clean", f"touch '{p}/r/filter-ran'; cat"), write(r / ".git/info/attributes", "a.txt filter=lfs\n")
    for w in (r, a, b, c):
        os.utime(w / "b.txt")
    time.sleep(1.1)
    before = snapshot(p)
    got = listed(p, "--all")
    assert got[str(a)]["state"] == "squashed" and got[str(b)]["state"] == "open", "the merge was tried"
    phorest(p, "list")
    after = snapshot(p)
    same({k for k in before | after if before.get(k) != after.get(k)}, set())
    same(os.listdir(lib.TMP / "tmpdir"), [])
    # The reference: git left alone does write here, so there was something to see.
    git(a, "-c", "core.fsmonitor=false", "status")
    assert snapshot(p) != before


@check("live", "a partial clone fetches nothing, and what cannot be told is not finished")
def partial_clone():
    p = place("partial_clone")
    r = repo(p / "r")
    git(r, "config", "uploadpack.allowFilter", "true"), git(r, "config", "uploadpack.allowAnySHA1InWant", "true")
    git(p, "clone", "-q", "--filter=blob:none", f"file://{r}", p / "c")
    c = p / "c"
    w = worktree(c, "w")
    # The work is in main, but to see that git needs the text of a file it does not have. A fetch would answer "squashed".
    edit(w, "line 5\n", "line 5 feat\n"), edit(r, "line 15\n", "line 15 main\n"), edit(r, "line 5\n", "line 5 feat\n", "other")
    git(c, "fetch", "-q")
    missing = lambda: [l for l in git(c, "rev-list", "--objects", "--all", "--missing=print").split("\n") if l.startswith("?")]
    assert missing(), "something is left to fetch"
    before = snapshot(c), missing()
    same(listed(p, "--repo", c)[str(w)]["state"], "open")
    same((snapshot(c), missing()), before)


# Blockers


@check("live", "files that would be lost are named: changed, untracked, ignored, hidden, and set up submodules")
def file_blockers():
    p = place("file_blockers")
    r = repo(p / "r")
    git(r, "submodule", "-q", "add", repo(p / "lib"), "sub"), git(r, "commit", "-qm", "sub")
    want, ws = {}, {}

    def case(name, **blockers):
        ws[name] = w = worktree(r, name)
        want[name] = {k: sorted(v) for k, v in blockers.items()}
        return w

    case("clean")
    write(case("caches") / "target/x")
    write(case("edited", changed=["a.txt"]) / "a.txt", "edit\n")
    w = case("staged-then-put-back", changed=["a.txt"])
    write(w / "a.txt", "only in the index\n"), git(w, "add", "a.txt"), write(w / "a.txt", lib.LINES)
    (case("deleted", changed=["b.txt"]) / "b.txt").unlink()
    git(case("renamed", changed=["new name"]), "mv", "b.txt", "new name")
    git(r, "config", "core.fileMode", "false")
    (case("mode", changed=["b.txt"]) / "b.txt").chmod(0o755)
    w = case("untracked", untracked=["new\nline", "d/x"])
    write(w / "new\nline"), write(w / "d/x")
    w = case("ignored", ignored=[".env", "logs/"])
    write(w / ".env"), write(w / "logs/1"), write(w / "logs/deep/2")
    w = case("skip-worktree", hidden=["a.txt"])
    git(w, "update-index", "--skip-worktree", "a.txt"), write(w / "a.txt", "hidden edit\n")
    w = case("assume-unchanged", hidden=["a.txt", "b.txt"])
    git(w, "update-index", "--assume-unchanged", "a.txt", "b.txt"), write(w / "a.txt", "hidden edit\n")
    w = case("sparse")  # flagged too, but not on disk
    git(w, "sparse-checkout", "set", "--no-cone", "a.txt")
    assert not (w / "b.txt").exists()
    git(case("submodule-set-up", submodule=["sub"]), "submodule", "-q", "update", "--init")
    w = case("submodule-moved", submodule=["sub"], changed=["sub"])
    git(w, "submodule", "-q", "update", "--init"), commit(w / "sub", "own")
    git(r, "config", "submodule.sub.ignore", "all")
    w = case("nested-repository", untracked=["nest/"])
    git(w, "init", "-q", "nest")
    got = listed(p)
    for name, w in ws.items():
        same({k: sorted(v) for k, v in kinds(got[str(w)]).items()}, want[name], name)
    # The reference: plain git deletes these without a word.
    for name in ("ignored", "skip-worktree", "assume-unchanged"):
        git(r, "worktree", "remove", ws[name])


@check("live", "commits that nothing else holds are named")
def commit_blockers():
    p = place("commit_blockers")
    r = repo(p / "r")
    names = "own other tagged pushed merged squashed reset detached private rebasing merged-private".split()
    ws = {n: worktree(r, n) for n in names}
    for n, w in ws.items():
        commit(w, f"1-{n}"), commit(w, f"2-{n}")
    origin_of(p, r)
    git(r, "branch", "keeps", "other")
    git(ws["tagged"], "tag", "-a", "-m", "x", "v1")
    git(r, "push", "-q", "origin", "pushed")
    for n in ("merged", "merged-private"):
        git(r, "merge", "-q", "--no-ff", "--no-edit", n)
    git(r, "merge", "-q", "--squash", "squashed"), git(r, "commit", "-qm", "squash")
    git(ws["reset"], "reset", "-q", "--hard", "HEAD~2")
    git(ws["detached"], "checkout", "-q", "--detach"), commit(ws["detached"], "3")
    extra = {}
    for n in ("private", "merged-private"):
        tree = git(ws[n], "rev-parse", "HEAD^{tree}")
        extra[n] = git(ws[n], "commit-tree", "-m", "mine", "-p", "HEAD", tree)
        git(ws[n], "update-ref", "refs/worktree/mine", extra[n])
    # By another committer, since within one second git would give the same commit again.
    git(ws["rebasing"], "rebase", "-q", "-f", "--exec", "false", "HEAD~1", ok=False, env={"GIT_COMMITTER_NAME": "again"})

    log = lambda *refs: set(git(r, "log", "--format=%H", *refs).split())
    base = log("main")
    want = {n: set() for n in names}
    want["own"] = log("refs/heads/own") - base
    want["pushed"] = log("refs/heads/pushed") - base  # only another branch on origin has them
    want["private"] = (log("refs/heads/private") - base) | {extra["private"]}
    want["merged-private"] = {extra["merged-private"]}
    want["detached"] = {git(ws["detached"], "rev-parse", "HEAD")}  # the other two are on the branch detached
    want["rebasing"] = (log("refs/heads/rebasing") | log(git(ws["rebasing"], "rev-parse", "HEAD"))) - base
    same([len(want[n]) for n in names], [2, 0, 0, 2, 0, 0, 0, 1, 3, 3, 1], "the reference")
    got = listed(p, "--repo", r)
    for n, w in ws.items():
        same(set(kinds(got[str(w)]).get("commits", [])), want[n], n)

    # Merged on origin only: origin's main has the commits.
    q = place("commit_blockers2")
    s = repo(q / "s")
    w = worktree(s, "w")
    commit(w, "1"), origin_of(q, s)
    git(s, "push", "-q", "origin", "w:main"), git(s, "fetch", "-q")
    same(kinds(listed(q)[str(w)]), {})


@check("rule", "a rebase, merge, cherry-pick, revert or bisect under way is named")
def operation_blockers():
    p = place("operation_blockers")
    r = repo(p / "r")
    ws = {n: worktree(r, n) for n in ("rebase", "merge", "cherry-pick", "revert", "bisect", "none")}
    for n, w in ws.items():
        edit(w, "line 5\n", f"line 5 {n}\n"), edit(w, "line 5 ", "line five ")
    edit(r, "line 5\n", "line 5 main\n")
    for n, args in {"rebase": ["main"], "merge": ["main"], "cherry-pick": ["main"], "revert": ["HEAD~"]}.items():
        git(ws[n], n, *args, ok=False)
    git(ws["bisect"], "bisect", "start", "HEAD", "HEAD~2")
    got = listed(p)
    for n, w in ws.items():
        b = kinds(got[str(w)])
        same(b.get("operation"), None if n == "none" else [n], n)
        same(b.get("changed"), ["a.txt"] if n not in ("none", "bisect") else None, n + ", the conflict")


@check("live", "locked, nested and main are named, whatever else is there")
def fixed_blockers():
    p = place("fixed_blockers")
    r = repo(p / "r")
    lock, bare_lock = worktree(r, "lock"), worktree(r, "bare-lock")
    git(r, "worktree", "lock", "--reason", 'two\nlines "quoted"', lock), git(r, "worktree", "lock", bare_lock)
    outer = worktree(r, "outer")
    inner = worktree(r, "inner", at=outer / "logs/inner")  # git names only logs/
    worktree(r, "outer2")  # begins with the same letters
    other = repo(p / "s")
    foreign = worktree(other, "foreign", at=outer / "target/foreign")  # of another repository, in a known cache
    got = listed(p, "--all")
    by = {w["name"]: kinds(w) for w in got.values()}
    same(by["lock"], {"locked": ['two\nlines "quoted"']})
    same(set(by["bare-lock"]), {"locked"})
    same(sorted(by["outer"]["nested"]), sorted([str(inner), str(foreign)]))
    same(by["outer"]["ignored"], ["logs/"])
    same(by["outer2"], {})
    assert "main" in by["r"] and "commits" not in by["r"], by["r"]
    same(set(by["r"]["nested"]), {k for k in got if k.startswith(str(r) + "/")})
    git(r, "checkout", "-q", "-b", "side")
    m = worktree(r, "m", "-q", start="main")
    same(set(kinds(listed(p)[str(m)])), {"main"})
    # The reference: git refuses the first, and deletes the worktree inside the second without a word.
    assert run_git_fails(r, "worktree", "remove", lock)


def run_git_fails(d, *args):
    return lib.run(["git", *args], d).returncode != 0


@check("live", "a folder that is gone or holds something else is missing, and its numbers are not known")
def missing():
    p = place("missing")
    r = repo(p / "r")
    ws = {n: worktree(r, n) for n in ("gone", "gone-locked", "plain", "clone", "copy", "fine", "file")}
    out = worktree(r, "moved", at=p / "moved")
    commit(ws["gone"], "only-here")
    git(r, "worktree", "lock", ws["gone-locked"])
    for n in ("gone", "gone-locked", "plain", "clone", "copy", "file"):
        shutil.rmtree(ws[n])
    write(ws["plain"] / "x"), write(ws["file"])
    git(r, "clone", "-q", r, ws["clone"])
    shutil.copytree(ws["fine"], ws["copy"])
    out.rename(p / "elsewhere")
    ws["moved"] = out
    # The reference for the plain one: git answers there for the main checkout.
    same(git(ws["plain"], "rev-parse", "--show-toplevel"), str(r))
    got = listed(p)
    same(set(got), set(map(str, ws.values())))
    for n, w in ws.items():
        g, b = got[str(w)], kinds(got[str(w)])
        same("missing" in b, n != "fine", n)
        if n != "fine":
            same([g[k] for k in ("changed", "untracked", "ignored")], [None] * 3, n)
            same(b["missing"], [str(w)], n)
            assert "unknown" not in b, (n, b)
    assert "locked" in kinds(got[str(ws["gone-locked"])])
    same(kinds(got[str(ws["gone"])])["commits"], [git(r, "rev-parse", "refs/heads/gone")])
    same(got[str(ws["gone"])]["branch"], "gone")
    assert run_git_fails(r, "worktree", "remove", ws["clone"])


@check("rule", "a question without an answer is unknown, and never passes for an empty answer")
def unknown():
    p = place("unknown")
    r = repo(p / "r")
    ws = {n: worktree(r, n) for n in ("index", "fine", "shut")}
    index = Path(git(ws["index"], "rev-parse", "--absolute-git-dir")) / "index"
    index.write_text("nonsense")
    write(ws["shut"] / "d/x"), write(ws["shut"] / ".env")
    (ws["shut"] / "d").chmod(0)
    got = listed(p)
    (ws["shut"] / "d").chmod(0o755)
    same([got[str(ws["index"])][k] for k in ("changed", "untracked", "ignored")], [None] * 3)
    assert kinds(got[str(ws["index"])])["unknown"]
    same([got[str(ws["shut"])][k] for k in ("changed", "untracked", "ignored")], [None] * 3)
    b = kinds(got[str(ws["shut"])])
    assert b["unknown"] and b["ignored"] == [".env"], b
    same(kinds(got[str(ws["fine"])]), {})


@check("live", "a worktree on another disk than its git folder is named")
def other_disk():
    p = place("other_disk")
    r = repo(p / "r")
    image, disk = p / "image.dmg", p / "disk"
    made = lib.run(["hdiutil", "create", "-quiet", "-size", "10m", "-fs", "HFS+", "-volname", "phorest-check", image], p)
    assert made.returncode == 0, made.stderr
    disk.mkdir()
    on = lib.run(["hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", disk, image], p)
    assert on.returncode == 0, on.stderr
    try:
        w = worktree(r, "far", at=disk / "far")
        near = worktree(r, "near")
        assert os.stat(w).st_dev != os.stat(near).st_dev
        got = listed(p)
        same(kinds(got[str(w)]), {"other-disk": [str(w)]})
        same(kinds(got[str(near)]), {})
    finally:
        off = lib.run(["hdiutil", "detach", "-quiet", "-force", disk], p)
        assert off.returncode == 0, off.stderr


# Who is in it


class started:
    """Processes that say when they are in place, and are gone at the end."""

    def __init__(self):
        self.all = []

    def __enter__(self):
        return self

    def __call__(self, line, cwd):
        p = subprocess.Popen(["/bin/sh", "-c", line + "; echo ready; exec /bin/sleep 300"], cwd=cwd, env=lib.ENV, stdout=subprocess.PIPE)
        self.all.append(p)
        assert p.stdout.readline() == b"ready\n"
        # The shell says ready just before it becomes the sleep.
        for _ in range(100):
            if self.program(p.pid) == "sleep":
                return p.pid
            time.sleep(0.05)
        raise AssertionError("the process did not start")

    @staticmethod
    def program(pid):
        return subprocess.run(["/bin/ps", "-o", "ucomm=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()

    def __exit__(self, *_):
        for p in self.all:
            p.kill(), p.wait()


def lsof_says(pid, path):
    """Asked for this one process, where phorest asks for all."""
    out = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", "-p", str(pid), "-d", "cwd,3", "-F", "n"], capture_output=True, env=lib.ENV).stdout
    return any(l == b"n" + str(path).encode() for l in out.split(b"\n"))


@check("live", "a program with its folder or an open file in the worktree is seen, one beside it is not")
def busy():
    p = place("busy")
    r = repo(p / "r")
    names = ["cwd", "deep", "file", "file2", "idle", "caf" + chr(0xE9), "cafe" + chr(0x301) + "2", "new\nline", "back\\slash", "tab\tx"]
    ws = {n: worktree(r, n, "-b", f"b{i}", at=p / "w" / n) for i, n in enumerate(names)}
    write(ws["deep"] / "a/b/c")
    (p / "link").symlink_to(ws["cwd"])
    with started() as start:
        want = {n: set() for n in names}
        for n in names[5:]:
            want[n].add(start(":", ws[n]))
        want["cwd"] = {start(":", ws["cwd"]), start(":", p / "link")}
        want["deep"].add(start(":", ws["deep"] / "a/b"))
        want["file"].add(start("exec 3<'%s'" % (ws["file"] / "a.txt"), p))
        assert all(lsof_says(pid, ws["cwd"]) for pid in want["cwd"]) and all(lsof_says(pid, ws["file"] / "a.txt") for pid in want["file"])
        got = {w["name"]: w for w in listed(p).values()}
        by = {n: next(w for k, w in got.items() if os.path.samefile(w["path"], ws[n])) for n in names}
        for n in names:
            same({b["pid"] for b in by[n]["busy"]}, want[n], n)
            same({(b["program"], b["pane"]) for b in by[n]["busy"]}, {("sleep", None)} if want[n] else set(), n)
            same("busy" in kinds(by[n]), bool(want[n]), n)
        # The caller's own shell counts, phorest itself and the git it runs do not.
        out = lib.run(["/bin/sh", "-c", f"echo $$; '{lib.PHOREST}' list --json; :"], ws["idle"], {"PHOREST_ROOT": str(p)}).stdout.split(b"\n", 1)
        idle = next(w for w in json.loads(out[1])["worktrees"] if w["name"] == "idle")
        same([b["pid"] for b in idle["busy"]], [int(out[0])])
        same(listed(p, cwd=ws["idle"])[str(ws["idle"])]["busy"], [])
    same([w["name"] for w in listed(p).values() if w["busy"]], [], "they have ended")


@check("rule", "when lsof fails, or does not even show its caller, who is in it is unknown")
def busy_unknown():
    p = place("busy_unknown")
    w = worktree(repo(p / "r"), "w")
    for i, script in enumerate(["exit 1", "exit 0", "echo p1; echo cinit; echo fcwd; echo n/; exit 0", None]):
        fake = p / f"bin{i}/lsof"
        path = f"{fake.parent}:{lib.ENV['PATH']}"
        if script:
            executable(fake, f"#!/bin/sh\n{script}\n")
        else:
            path = "/usr/bin:/bin"  # no lsof at all
        got = listed(p, env={"PATH": path})[str(w)]
        same(got["busy"], None, str(script))
        same(set(kinds(got)), {"unknown"}, str(script))


# The shape of `ph ls --json`, taken on 2026-12-24 with every value replaced.
PH = [dict(pane="p7", parent="p1", tab=2, tab_name="t", folder="", program="zsh", kind="claude", session="s", state="working",
           message="", shell=True, focused=False, temporary=False, zoomed=False)]


@check("recorded", "a program is shown with its ph pane, and ph is asked only when PH_SOCK is set")
def busy_pane():
    p = place("busy_pane")
    r = repo(p / "r")
    w, two = worktree(r, "w"), worktree(r, "two")
    panes = [PH[0] | {"folder": str(w)}, PH[0] | {"folder": str(two), "pane": "p8"}, PH[0] | {"folder": str(two), "pane": "p9"}]
    write(p / "panes.json", json.dumps(panes))
    executable(p / "bin/ph", f"#!/bin/sh\necho \"$*\" >> '{p}/asked'\ncat '{p}/panes.json'\n")
    env = {"PATH": f"{p}/bin:{lib.ENV['PATH']}"}
    with started() as start:
        start(":", w), start(":", two)
        same([b["pane"] for b in listed(p, env=env)[str(w)]["busy"]], [None])
        assert not (p / "asked").exists()
        got = listed(p, env=env | {"PH_SOCK": "/nowhere"})
        same([b["pane"] for b in got[str(w)]["busy"]], ["p7"])
        same([b["pane"] for b in got[str(two)]["busy"]], [None], "two panes there, so which one is not known")
        same((p / "asked").read_text(), "ls --json\n")
        write(p / "panes.json", "nonsense")
        same([b["pane"] for b in listed(p, env=env | {"PH_SOCK": "/nowhere"})[str(w)]["busy"]], [None])


# Disk and the list as text


@check("live", "size is what du counts, and null when nobody asked or du could not look")
def size():
    p = place("size")
    r = repo(p / "r")
    w, shut, gone = worktree(r, "w"), worktree(r, "shut", at=p / "shut"), worktree(r, "gone")
    write(w / "logs/big", "x" * 3_000_000), write(w / "target/more", "y" * 500_000), os.link(w / "logs/big", w / "logs/same")
    with open(w / "sparse", "wb") as f:
        f.truncate(50_000_000)
    write(shut / "d/x")
    shutil.rmtree(gone)
    (shut / "d").chmod(0)
    got, plain = listed(p, "--size", "--all"), listed(p)
    (shut / "d").chmod(0o755)
    for x in (w, r):
        blocks = subprocess.run(["/usr/bin/du", "-s", x], capture_output=True, env={"BLOCKSIZE": "512"}).stdout.split()[0]
        same(got[str(x)]["size"], int(blocks) * 512, x.name)
    assert 3_500_000 < got[str(w)]["size"] < 4_500_000, "neither links nor holes count"
    same([got[str(x)]["size"] for x in (shut, gone)], [None, None])
    same({x["size"] for x in plain.values()}, {None})


# Pinned although it is no answer of phorest: git's start is most of the time of a list, and one more question for each
# worktree is seen by nobody until somebody has very many of them. Fewer calls are welcome, more need a reason.
@check("rule", "a list starts git only so often for each worktree, and most questions once for a repository")
def git_calls():
    p, tools = place("git_calls"), place("git_calls_tools")
    executable(tools / "git", f'#!/bin/sh\necho x >>"{tools}/calls"\nexec /usr/bin/git "$@"\n')
    r = repo(p / "r")

    def calls():
        write(tools / "calls", "")
        states = {w["name"]: w["state"] for w in listed(p, env={"PATH": f"{tools}:{lib.ENV['PATH']}"}).values()}
        return states, len((tools / "calls").read_text().split())

    def squashed():
        commit(worktree(r, "squashed"), "s"), git(r, "merge", "-q", "--squash", "squashed"), git(r, "commit", "-qm", "squash")

    steps = [
        # Two for the current folder, worktree list, and two for the refs. Status, ls-files and rev-list are for the
        # worktree.
        ("fresh", "new", 5 + 3, lambda: worktree(r, "fresh")),
        ("ignored", "new", 3, lambda: write(worktree(r, "ignored") / ".env")),
        ("unmoved", "open", 3, lambda: commit(worktree(r, "unmoved"), "u")),
        # Two trial merges, each with a question for the merge drivers, and the tree of the start. Main has moved now, so the
        # one before needs a trial merge too.
        ("squashed", "squashed", 8 + 2, squashed),
        ("open", "open", 5, lambda: commit(worktree(r, "open", start="HEAD~"), "o")),
        # Its commit is the tip of no branch.
        ("detached", "detached", 5, lambda: commit(worktree(r, "detached", "--detach"), "d")),
    ]
    before = 0
    for name, state, most, make in steps:
        make()
        states, now = calls()
        same(states[name], state, name)
        assert now - before <= most, f"{name}: {now - before} calls more, not {most}"
        before = now


@check("rule", "list --json has exactly the fields of ADR-002")
def fields():
    p = place("fields")
    worktree(repo(p / "r"), "w")
    doc = answer(p, "list")
    same(list(doc), ["worktrees"])
    same(list(doc["worktrees"][0]), ["repo", "name", "path", "branch", "head", "main_checkout", "state", "finished", "committed", "ahead",
                                      "behind", "changed", "untracked", "ignored", "busy", "blockers", "size"])
    same(answer(place("fields_none"), "list"), {"worktrees": []})


@check("rule", "the text list has one line per worktree under its repository, with an age that no time zone changes")
def list_text():
    p = place("list_text")
    r = repo(p / "r")
    now = int(time.time())
    for name, ago, want in (("aa", 5 * 60 + 30, "5m"), ("bb", 3 * 3600 + 60, "3h"), ("cc", 5 * 86400 + 60, "5d"), ("dd", 800 * 86400, "2y"), ("ee", -7200, "now")):
        w = worktree(r, name, "-b", f"b-{name}")
        write(w / name), git(w, "add", name), git(w, "commit", "-qm", "x", env={"GIT_COMMITTER_DATE": f"{now - ago} -0500"})
        write(w / ".env")
    git(r, "merge", "-q", "--no-ff", "--no-edit", "b-bb")
    odd = worktree(r, "red\x1b[31m\nline", "-b", "odd")
    out = phorest(p, "list")
    same(out.returncode, 0)
    same(phorest(p, "list", env={"TZ": "Pacific/Auckland"}).stdout, out.stdout)
    lines = out.stdout.decode().split("\n")
    assert str(r) in lines[0]
    row = {n: next(l.split() for l in lines if f"b-{n}" in l) for n in ("aa", "bb", "cc", "dd", "ee")}
    same([row[n][0] for n in row], list(row))
    same([row[n][3] for n in row], ["5m", "3h", "5d", "2y", "now"])
    same([row[n][2] for n in row], ["open", "merged", "open", "open", "open"])
    assert all("ignored" in " ".join(row[n]) for n in row)
    assert b"\x1b" not in out.stdout, "neither colours in a pipe nor escapes from a name"
    same(len([l for l in lines if " odd " in l]), 1)
    assert "missing" not in out.stdout.decode()
    shutil.rmtree(odd)
    assert "missing" in phorest(p, "list").stdout.decode()
    sized = phorest(p, "list", "--size").stdout.decode()
    assert "K" in sized.split("b-aa")[1].split("\n")[0], sized
    assert phorest(place("list_text_none"), "list").stdout.strip()


# Go


@check("rule", "go prints the path of an exact name or branch, else of the one that holds the part in any case")
def go():
    p = place("go")
    r, s = repo(p / "shop"), repo(p / "store")
    login = worktree(r, "login", "-b", "feat/sign-in")
    log = worktree(r, "log")
    cart, cart2 = worktree(r, "cart"), worktree(s, "cart")
    odd = worktree(s, "Ünï x", "-b", "odd")
    det = worktree(s, "loose", "--detach")
    for part, want in {"log": log, "login": login, "feat/sign-in": login, "SIGN": login, "shop/cart": cart, "store/cart": cart2, "E/CART": cart2,
                       "ünï": odd, "oos": det, "shop": r}.items():
        same(answer(p, "go", part), {"path": str(want)}, part)
        out = phorest(p, "go", part)
        same((out.returncode, out.stdout.decode()), (0, f"{want}\n"), part)
    # It takes no path, so the folder it runs in never changes the answer.
    for part, cwd in ((".", cart), ("login/", login.parent), ("../login", cart), (str(login), p), ("store/.github/worktrees/cart", p)):
        same(answer(p, "go", part, cwd=cwd, code=1)["matches"], [], part)
    for part, want in {"cart": [cart, cart2], "lo": [login, log, det], "nowhere": [], "logi/": [], "login/": []}.items():
        doc = answer(p, "go", part, code=1)
        same((set(doc), set(doc["matches"])), ({"error", "matches"}, set(map(str, want))), part)
        out = phorest(p, "go", part)
        same((out.returncode, out.stdout), (1, b""), part)
        assert all(str(w) in out.stderr.decode() for w in want)
    shutil.rmtree(log)
    same(set(answer(p, "go", "log", code=1)), {"error", "matches"}, "nobody can enter a folder that is gone")
    for args in (["go"], ["go", "a", "b"], ["go", "a", "--all"]):
        answer(p, *args, code=2)


@check("live", "go still knows the branch of a stopped rebase, and takes a name that begins with a dash")
def go_odd():
    p = place("go_odd")
    r = repo(p / "r")
    w, dash = worktree(r, "w", "-b", "topic"), worktree(r, "x", "-b", "y", at=p / "-x")
    commit(w, "1"), commit(w, "2")
    git(w, "rebase", "-q", "-f", "--exec", "false", "HEAD~1", ok=False)
    same(git(w, "branch", "--show-current"), "")
    same(answer(p, "go", "topic"), {"path": str(w)})
    same(phorest(p, "go", "-x").stdout.decode(), f"{dash}\n")
    same(phorest(p, "go", "--", "-x").stdout.decode(), f"{dash}\n")


@check("live", "the zsh function from phorest shell enters the worktree, and leaves everything else alone")
def shell():
    p = place("shell")
    r = repo(p / "r")
    w = worktree(r, "with space", "-b", "ws")
    worktree(r, "a1"), worktree(r, "a2")
    same(answer(p, "shell"), {"shell": phorest(p, "shell").stdout.decode()})

    def zsh(line):
        env = {"PHOREST_ROOT": str(p), "PATH": f"{lib.PHOREST.parent}:{lib.ENV['PATH']}"}
        out = lib.run(["/bin/zsh", "-f", "-c", f'eval "$(phorest shell)"\n{line}\necho "[$?] $PWD"'], p, env)
        return out.stdout.decode().rstrip("\n").split("\n"), out.stderr.decode()

    same(zsh("phorest go space"), ([f"[0] {w}"], ""))
    out, err = zsh("phorest go a")
    same(out, [f"[1] {p}"])
    assert "a1" in err and "a2" in err
    out, err = zsh("phorest go space --json")
    same((json.loads(out[0]), out[1:]), ({"path": str(w)}, [f"[0] {p}"]))
    same(zsh("phorest nonsense")[0], [f"[2] {p}"])
    out, _ = zsh("phorest list")
    assert "with space" in "".join(out) and out[-1] == f"[0] {p}"
    assert "usage" in "".join(zsh("phorest go --help")[0])


# Diff


@check("live", "diff names the commits and every file that differs from where the branch left main")
def diff():
    p = place("diff")
    r = repo(p / "r")
    for n in ("gone", "old name", "kept", "script"):
        write(r / n, "".join(f"{n} {i}\n" for i in range(9)))
    (r / "bin").write_bytes(b"\0\1\2")
    git(r, "add", "."), git(r, "commit", "-qm", "more")
    base = git(r, "rev-parse", "HEAD")
    w = worktree(r, "w", "-b", "feat")
    commit(w, "new\nline", "1\n2\n", "first: a subject"), edit(w, "line 5\n", "line 5 feat\n", "second")
    git(w, "rm", "-q", "gone"), git(w, "mv", "old name", "new name"), git(w, "commit", "-qm", "third\n\nwith a body")
    commit(r, "main-only")  # what main did since is not the branch's
    edited = (w / "a.txt").read_text().replace("line 9\n", "")
    write(w / "a.txt", edited)  # not staged
    write(w / "staged", "1\n2\n3\n"), git(w, "add", "staged")
    write(w / "d/loose file", "1\n2"), (w / "bin").write_bytes(b"\0\1\2\3"), (w / "raw").write_bytes(b"\0")
    write(w / ".env"), write(w / "b.txt", "other\n"), write(w / "b.txt", "base\n")  # ignored, and touched only
    git(w, "init", "-q", "nest")
    before = snapshot(r)
    got = answer(p, "diff", "feat")
    same({k for k, v in snapshot(r).items() if before.get(k) != v}, set(), "nothing is written")
    same(os.listdir(lib.TMP / "tmpdir"), [])
    same(list(got), ["base", "commits", "files"])
    same(got["base"], base)
    subjects = ["third", "second", "first: a subject"]
    same(got["commits"], [{"commit": git(w, "rev-parse", f"HEAD~{i}"), "subject": s} for i, s in enumerate(subjects)])
    same({f["path"]: (f["status"], f["added"], f["deleted"]) for f in got["files"]}, {
        "a.txt": ("M", 1, 2), "new\nline": ("A", 2, 0), "gone": ("D", 0, 9), "new name": ("R", 0, 0), "staged": ("A", 3, 0),
        "d/loose file": ("?", 2, 0), "bin": ("M", None, None), "raw": ("?", None, None), "nest/": ("?", None, None)})
    text = phorest(p, "diff", "feat").stdout.decode()
    assert all(x in text for x in (base[:7], "second", "a.txt", "d/loose file", "new\\nline")), text
    # The reference: put the patch on a checkout of the base, and the files are those of the worktree. A patch for reading
    # does not hold binary files, so there are none.
    git(w, "checkout", "bin"), (w / "raw").unlink()
    for d, args in {"plain": (), "in color": ("-c", "color.ui=always", "-c", "diff.noprefix=true", "-c", "diff.external=false")}.items():
        for i, k in enumerate(args[1::2]):
            git(r, "config", *k.split("="))
        out = phorest(p, "diff", "r/w", "--patch").stdout
        copy = worktree(r, f"copy-{len(args)}", "--detach", start=base)
        write(p / "patch", ""), (p / "patch").write_bytes(out[out.index(b"diff --git"):])
        git(copy, "apply", p / "patch")
        files = lambda x: {str(f.relative_to(x)): f.read_bytes() for f in x.rglob("*") if f.is_file() and "nest" not in f.parts and f.name not in (".git", ".env")}
        same(files(copy), files(w), d)


@check("live", "diff in its other shapes: a conflict, nothing changed, a merged main, no main, no such worktree")
def diff_shapes():
    p = place("diff_shapes")
    r = repo(p / "r")
    ws = {n: worktree(r, n) for n in ("conflict", "same", "pulled", "gone")}
    lone = worktree(r, "lone")
    edit(ws["conflict"], "line 5\n", "line 5 mine\n"), edit(r, "line 5\n", "line 5 main\n")
    first = git(r, "rev-parse", "HEAD~")
    git(ws["conflict"], "merge", "main", ok=False)
    got = answer(p, "diff", "conflict")
    same((got["base"], [f["path"] for f in got["files"]], len(got["commits"])), (first, ["a.txt"], 1))
    same(answer(p, "diff", "same"), {"base": first, "commits": [], "files": []})
    commit(ws["pulled"], "own"), git(ws["pulled"], "merge", "-q", "--no-edit", "main")
    got = answer(p, "diff", str(ws["pulled"]))
    same((got["base"], [f["path"] for f in got["files"]]), (git(r, "rev-parse", "main"), ["own"]), "what came from main is not its own")
    git(lone, "checkout", "-q", "--orphan", "alone"), git(lone, "commit", "-qm", "root")
    shutil.rmtree(ws["gone"])
    worktree(repo(p / "s", "trunk"), "nomain")
    worktree(r, "twice"), worktree(p / "s", "twice")
    for name in ("alone", "gone", "nomain", "nothing", "conf"):
        assert answer(p, "diff", name, code=1)["error"], name
    same(len(answer(p, "diff", "twice", code=1)["matches"]), 2)
    same(answer(p, "diff", "s/twice", code=1).get("matches"), None, "found, but there is no main")
    out = phorest(p, "diff", "conflict")
    same(out.returncode, 0)
    assert b"a.txt" in out.stdout and b"edit" in out.stdout and first[:7].encode() in out.stdout
    answer(p, "diff", code=2)
