"""Phase 1: what list, go, diff and shell say, against git asked in another way than wtt asks it."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import lib
from lib import answer, check, commit, git, kinds, listed, place, repo, same, worktree, write, wtt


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
    same(set(listed(p, env={"WTT_ROOT": f"{p}:{q}:{p}/nowhere:"})), {str(out), str(far)})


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
    r = wtt(p, "list")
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
        r = wtt(p, *args)
        same((r.returncode, r.stdout), (2, b""), str(args))
        assert r.stderr
        assert set(answer(p, *args, code=2)) == {"error"}, args
    same(wtt(p, "--help").returncode, 0)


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
