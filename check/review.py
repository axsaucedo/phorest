"""What an adversarial review found: sequences of real events after which the promise of ADR-001 does not hold."""

import os
import re
import shutil
import subprocess
import time

import lib
from effects import Cut, age, attack, back, calm, files, in_trash, note, run_git_fails, trash, whole
from lib import answer, check, commit, executable, git, kinds, listed, place, repo, same, worktree, write, phorest


@check("live", "commits in a submodule that git submodule deinit took down are named before the worktree goes")
def deinit_submodule():
    p = place("deinit_submodule")
    s, r = repo(p / "s"), repo(p / "r")
    git(r, "submodule", "add", "-q", s, "sub"), git(r, "commit", "-qm", "sub")
    w = worktree(r, "w")
    git(w, "submodule", "update", "-q", "--init")
    c = commit(w / "sub", "mine")
    git(w, "submodule", "deinit", "-q", "-f", "sub")
    kept = r / ".git/worktrees/w/modules/sub"
    assert not run_git_fails(kept, "cat-file", "-e", c) and run_git_fails(s, "cat-file", "-e", c), "the fixture"
    same(kinds(listed(p)[str(w)]), {"submodule": ["sub"]})
    answer(p, "remove", "w", code=1)


@check("live", "a commit made on a detached HEAD and left behind by a switch is named before the worktree goes")
def left_behind():
    p = place("left_behind")
    r = repo(p / "r")
    w = worktree(r, "w")
    commit(w, "merged"), git(r, "merge", "-q", "--no-ff", "--no-edit", "w")
    git(w, "switch", "-q", "--detach")
    c = commit(w, "only in the reflog of HEAD")
    git(w, "switch", "-q", "w")
    same(git(r, "for-each-ref", "--contains", c), "", "the fixture")
    same(kinds(answer(p, "remove", "w", code=1)), {"commits": [c]})


@check("live", "the edits that a merge in progress put aside come back from the trash, also after gc")
def merge_autostash():
    p = place("merge_autostash")
    r = repo(p / "r")
    w = worktree(r, "w")
    git(r, "switch", "-qc", "other"), write(r / "b.txt", "theirs\n"), git(r, "commit", "-qam", "theirs"), git(r, "switch", "-q", "main")
    write(w / "b.txt", "ours\n"), git(w, "commit", "-qam", "ours")
    write(w / "a.txt", "not committed\n")
    git(w, "merge", "-q", "--autostash", "other", ok=False)
    stash = (r / ".git/worktrees/w/MERGE_AUTOSTASH").read_text().strip()
    t = answer(p, "remove", "w", "--force")["removed"]
    attack(r)
    assert not run_git_fails(r, "cat-file", "-e", stash), "git gc deleted what the merge had put aside"
    answer(p, "restore", t["id"])
    git(w, "merge", "--abort")
    same((w / "a.txt").read_text(), "not committed\n")


@check("live", "commits of private refs survive in the trash when the settings let gc keep no reflog")
def short_reflogs():
    p = place("short_reflogs")
    r = repo(p / "r")
    git(r, "config", "gc.reflogExpire", "now"), git(r, "config", "gc.reflogExpireUnreachable", "now")
    w = worktree(r, "w")
    mine = [git(w, "commit-tree", "-m", str(i), "HEAD^{tree}") for i in range(2)]
    for i, c in enumerate(mine):
        git(w, "update-ref", f"refs/worktree/{i}", c)
    t = answer(p, "remove", "w", "--force")["removed"]
    git(r, "gc", "-q", "--prune=now")
    answer(p, "restore", t["id"])
    same([c for c in mine if run_git_fails(r, "cat-file", "-e", c)], [], "lost commits")


def restored(p, r, id):
    """Restores after the repository went to r, and looks whether git can work with the result, wherever it is."""
    at = answer(p, "restore", id)["path"]
    same(git(at, "status", "--porcelain"), "")
    assert os.path.samefile(git(at, "rev-parse", "--path-format=absolute", "--git-common-dir"), r / ".git"), at
    return at


@check("live", "a worktree comes back from the trash after its repository was moved")
def moved_repository():
    p = place("moved_repository")
    r = repo(p / "r")
    commit(worktree(r, "w"), "mine")
    t = answer(p, "remove", "w", "--force")["removed"]
    r.rename(p / "new")
    same(git(restored(p, p / "new", t["id"]), "branch", "--show-current"), "w")


@check("live", "a worktree with relative paths comes back whole after its repository was moved")
def moved_repository_relative():
    p = place("moved_repository_relative")
    r = repo(p / "r")
    git(r, "config", "worktree.useRelativePaths", "true")
    w = worktree(r, "w")
    git(w, "checkout", "-q", "--detach"), commit(w, "mine")
    t = answer(p, "remove", "w", "--force")["removed"]
    r.rename(p / "new")
    restored(p, p / "new", t["id"])


@check("live", "a repository with reftable is refused by remove, clean and land in plain words, and nothing changes")
def reftable():
    p = place("reftable")
    r = p / "r"
    r.mkdir()
    git(r, "init", "-q", "--ref-format=reftable"), commit(r, "a.txt")
    w = worktree(r, "w", at=p / "w")
    commit(w, "mine")
    before = files(w)
    said = [answer(p, *c, code=1)["error"] for c in (("remove", "w"), ("remove", "w", "--force"), ("land", "w"))]
    git(r, "merge", "-q", "--no-ff", "--no-edit", "w")
    said += [str(kinds(k)) for k in answer(p, "clean", "--yes")["kept"]]
    same([s for s in said if "reftable" not in s], [], "without the reason")
    same(len(said), 4)
    same(files(w), before)
    same(git(w, "branch", "--show-current"), "w")


@check("live", "a restore in a copy of a repository changes nothing in the original")
def copied_repository():
    p = place("copied_repository")
    r = repo(p / "r")
    commit(worktree(r, "w"), "mine")
    t = answer(p, "remove", "w", "--force")["removed"]
    subprocess.run(["/bin/cp", "-R", r, p / "copy"], check=True)
    before = files(r)
    phorest(p / "copy", "restore", t["id"])
    after = files(r)
    same(sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k)), [], "changed in the original")


@check("live", "a branch that another worktree checks out during the removal is not deleted under it")
def branch_taken_meanwhile():
    p = place("branch_taken_meanwhile")
    r = repo(p / "r")
    c = commit(worktree(r, "w"), "mine")
    # The agent comes right after HEAD in the trash has let go of the branch.
    executable(p / "bin/git", f"""#!/bin/sh
/usr/bin/git "$@"; code=$?
case "$*" in *"--no-deref HEAD"*) /usr/bin/git -C '{r}' worktree add -q '{p}/agent' w > /dev/null 2>&1;; esac
exit $code
""")
    answer(p, "remove", "w", "--force", env={"PATH": f"{p}/bin:{lib.ENV['PATH']}"})
    same(git(p / "agent", "symbolic-ref", "HEAD"), "refs/heads/w", "the fixture")
    same(git(p / "agent", "rev-parse", "--verify", "-q", "HEAD", ok=False), c)


@check("live", "a restore does not put a second worktree on a branch that is checked out by now")
def branch_held():
    p = place("branch_held")
    r = repo(p / "r")
    c = commit(worktree(r, "w"), "mine")
    t = answer(p, "remove", "w", "--force")["removed"]
    git(r, "worktree", "add", "-q", "-b", "w", p / "agent", c)
    phorest(p, "restore", t["id"])
    same(git(r, "worktree", "list", "--porcelain").count("branch refs/heads/w"), 1, "worktrees on the branch")


@check("live", "a restore leaves a branch alone whose name differs only in case")
def branch_in_other_case():
    p = place("branch_in_other_case")
    r = repo(p / "r")
    commit(worktree(r, "one", "-b", "feat/x"), "mine")
    t = answer(p, "remove", "one", "--force")["removed"]
    w = worktree(r, "two", "-b", "Feat/x")
    c = commit(w, "of the agent")
    git(r, "pack-refs", "--all")
    phorest(p, "restore", t["id"])
    same(git(w, "rev-parse", "HEAD"), c)


@check("live", "a removal does not break a worktree elsewhere whose repository lies inside")
def repository_inside():
    p = place("repository_inside")
    r = repo(p / "r")
    w = worktree(r, "w", at=p / "w")
    outside = worktree(repo(w / "clone"), "outside", at=p / "outside")
    commit(outside, "mine")
    phorest(p, "remove", w, "--force")
    same(run_git_fails(outside, "status"), False, "git status fails outside")


@check("rule", "trash from before, whose note has an absolute path, comes back where it was")
def note_from_before():
    p = place("note_from_before")
    r = repo(p / "r")
    w = worktree(r, "w")
    commit(w, "mine")
    t = answer(p, "remove", "w", "--force")["removed"]
    f = note(t)
    now = f.read_text()
    f.write_text(now.replace('"path":".github/worktrees/w"', f'"path":"{w}"'))
    assert f.read_text() != now, now
    # What held the commits of private refs then.
    git(in_trash(t), "update-ref", "--create-reflog", "refs/worktree/wtt", "HEAD")
    same(answer(p, "restore", t["id"]), {"path": str(w), "branch": "w"})
    same(git(w, "for-each-ref", "--format=%(refname)"), "refs/heads/main\nrefs/heads/w")


@check("live", "what holds commits for the trash is gone after a restore and after a purge")
def nothing_held_after():
    p = place("nothing_held_after")
    r = repo(p / "r")
    w = worktree(r, "a..b", "-b", "w")
    git(w, "update-ref", "refs/worktree/mine", git(w, "commit-tree", "-m", "mine", "HEAD^{tree}"))
    before = git(r, "for-each-ref")
    t = answer(p, "remove", "w", "--force")["removed"]
    assert git(r, "for-each-ref", "refs/wtt"), "nothing is held"
    answer(p, "restore", t["id"])
    same(git(r, "for-each-ref"), before)
    answer(p, "remove", "w", "--force"), answer(p, "trash", "--purge", "--days", "0")
    same(git(r, "for-each-ref", "refs/wtt"), "")


@check("live", "amended and rebased commits block nothing, and one left behind on a detached HEAD survives in the trash")
def left_behind_or_rewritten():
    p = place("left_behind_or_rewritten")
    r = repo(p / "r")
    w = worktree(r, "w")
    commit(w, "mine"), git(w, "commit", "-q", "--amend", "-m", "again")
    commit(r, "main.txt"), git(w, "rebase", "-q", "main")
    git(w, "switch", "-q", "--detach"), git(w, "switch", "-q", "w")
    git(r, "merge", "-q", "--no-ff", "--no-edit", "w")
    same(listed(p)[str(w)]["blockers"], [])
    git(r, "config", "gc.reflogExpire", "now"), git(r, "config", "gc.reflogExpireUnreachable", "now")
    git(w, "switch", "-q", "--detach")
    c = commit(w, "left")
    git(w, "switch", "-q", "w")
    t = answer(p, "remove", "w", "--force")["removed"]
    git(r, "gc", "-q", "--prune=now")
    assert not run_git_fails(r, "cat-file", "-e", c), "git gc deleted it"
    answer(p, "restore", t["id"])


@check("live", "edits that a merge put aside are named, and the commit that is merged survives in the trash without its branch")
def merge_in_trash():
    p = place("merge_in_trash")
    r = repo(p / "r")
    w = worktree(r, "w")
    write(w / "b.txt", "ours\n"), git(w, "commit", "-qam", "ours")
    git(w, "switch", "-qc", "other", "main"), write(w / "b.txt", "theirs\n"), git(w, "commit", "-qam", "theirs"), git(w, "switch", "-q", "w")
    write(w / "a.txt", "not committed\n"), git(w, "merge", "-q", "--autostash", "other", ok=False)
    same(kinds(listed(p)[str(w)])["operation"], ["merge", "merge autostash"])
    t = answer(p, "remove", "w", "--force")["removed"]
    git(r, "branch", "-qD", "other"), attack(r)
    answer(p, "restore", t["id"])
    write(w / "b.txt", "both\n"), git(w, "commit", "-qam", "merged")
    same((w / "a.txt").read_text(), "not committed\n")


@check("live", "a repository inside is named as nested when it has worktrees elsewhere, wherever it lies, and else not")
def repository_inside_named():
    p = place("repository_inside_named")
    r = repo(p / "r")
    w = worktree(r, "w", at=p / "w")
    a, b, _ = repo(w / "a"), repo(w / "logs/deep/b"), repo(w / "c")
    for n, x in zip("ab", (a, b)):
        worktree(x, n, at=p / f"outside-{n}")
    same(set(kinds(listed(p)[str(w)])["nested"]), {str(a), str(b)})
    same(set(kinds(answer(p, "remove", w, "--force", code=1))), {"nested", "untracked", "ignored"})
    for n, x in zip("ab", (a, b)):
        git(x, "worktree", "remove", p / f"outside-{n}")
    answer(p, "remove", w, "--force")


@check("live", "a worktree of a repository that phorest does not know is named as nested wherever it lies inside, and --force does not take it")
def unknown_worktree_inside():
    p = place("unknown_worktree_inside")
    other, lib = repo(p / "elsewhere/other"), repo(p / "elsewhere/lib")
    r = repo(p / "known/r")
    write(r / ".git/info/exclude", ".venv\ntarget\nlogs\n")
    git(r, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", lib, "sub"), git(r, "commit", "-qm", "sub")
    known = {"PHOREST_ROOT": p / "known"}
    for i, at in enumerate(("x", "new/deep/x", "logs/x", "target", ".venv/src/x", "sub/x")):
        w = worktree(r, f"w{i}")
        git(w, "-c", "protocol.file.allow=always", "submodule", "--quiet", "update", "--init")
        inner = worktree(other, f"inner{i}", at=w / at)
        write(inner / "unsaved.txt", "only here\n")
        for force in ((), ("--force",)):
            same(kinds(answer(p, "remove", w, *force, code=1, env=known)).get("nested"), [str(inner)], (at, force))
        same(git(inner, "status", "--short"), "?? unsaved.txt", at)
        # The submodule alone is still one that --force may pass.
        git(other, "worktree", "remove", "--force", inner)
        answer(p, "remove", w, "--force", env=known)
    # Its .git file has a relative path, or its repository is on a disk that is not there now.
    for i, (at, away) in enumerate((a, b) for a in ("x", "new/deep/x", "logs/x", "target/x") for b in (False, True)):
        w = worktree(r, f"v{i}")
        git(other, "-c", "worktree.useRelativePaths=true", "worktree", "add", "-qb", f"rel{i}", w / at)
        write(w / at / "unsaved.txt", "only here\n")
        if away:
            other.rename(p / "away")
        same(kinds(answer(p, "remove", w, "--force", code=1, env=known)).get("nested"), [str(w / at)], (at, away))
        if away:
            (p / "away").rename(other)
        same(git(w / at, "status", "--short"), "?? unsaved.txt", at)
    # What is left of a submodule whose git folder is gone is no worktree.
    w = worktree(r, "broken")
    write(w / "old/.git", f"gitdir: {r}/.git/modules/gone\n"), write(w / "old/file")
    answer(p, "remove", w, "--force", env=known)


@check("live", "a purge leaves what holds a worktree of another repository, however deep, names it, and still takes the rest")
def purge_keeps_other_worktrees():
    p = place("purge_keeps_other_worktrees")
    other, lib = repo(p / "elsewhere/other"), repo(p / "elsewhere/lib")
    r = repo(p / "known/r")
    git(r, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", lib, "sub"), git(r, "commit", "-qm", "sub")
    known = {"PHOREST_ROOT": p / "known"}
    held = {}
    for i, at in enumerate(("x", "target/x", "sub/x", "clone/x")):
        w = worktree(r, f"w{i}")
        git(w, "-c", "protocol.file.allow=always", "submodule", "--quiet", "update", "--init"), git(p, "clone", "-q", lib, w / "clone")
        t = answer(p, "remove", w, "--force", env=known)["removed"]
        inner = worktree(other, f"inner{i}", at=in_trash(t) / at)
        write(inner / "unsaved.txt", "only here\n")
        held[t["id"]] = t, inner
    # A clone with a worktree of its own goes as a whole. That one still has the path from before the removal.
    w = worktree(r, "whole")
    git(p, "clone", "-q", lib, w / "clone"), git(w / "clone", "worktree", "add", "-qb", "own", w / "own")
    whole = answer(p, "remove", w, "--force", env=known)["removed"]
    for t in (whole, *(t for t, _ in held.values())):
        age(t, 30)
    for days in ((), ("--days", "0")):
        rest = answer(p, "remove", worktree(r, "rest"), env=known)["removed"] if days else whole
        got = answer(p, "trash", "--purge", *days, code=1, env=known)
        same([t["id"] for t in got["purged"]], [rest["id"]], days)
        same({t["id"] for t in got["trash"]}, set(held), days)
        for _, inner in held.values():
            assert str(inner) in got["error"], got["error"]
            same(git(inner, "status", "--short"), "?? unsaved.txt", inner)
    for t, inner in held.values():
        git(other, "worktree", "remove", "--force", inner)
    same(len(answer(p, "trash", "--purge", "--days", "0", env=known)["purged"]), len(held))


@check("live", "files are named also where the settings of the worktree send git status to another folder")
def status_elsewhere():
    p = place("status_elsewhere")
    r = repo(p / "r")
    w = worktree(r, "w")
    shutil.copytree(r, p / "other", ignore=shutil.ignore_patterns(".git", ".github"))
    git(r, "config", "extensions.worktreeConfig", "true")
    git(w, "config", "--worktree", "core.worktree", p / "other")
    write(w / "unsaved.txt"), write(w / "a.txt", "edit\n")
    same(kinds(answer(p, "remove", w, code=1)), {"changed": ["a.txt"], "untracked": ["unsaved.txt"]})


@check("live", "a merge whose commit git has deleted already does not stop a removal")
def merge_already_gone():
    p = place("merge_already_gone")
    r = repo(p / "r")
    w = worktree(r, "w")
    c = git(w, "commit-tree", "-m", "gone", "-p", "HEAD", "HEAD^{tree}")
    git(w, "merge", "-q", "--no-ff", "--no-commit", c), git(r, "gc", "-q", "--prune=now")
    assert run_git_fails(r, "cat-file", "-e", c), "the fixture"
    answer(p, "restore", answer(p, "remove", "w", "--force")["removed"]["id"])


@check("live", "a purge that cannot delete the first file leaves a worktree that a restore still takes")
def purge_not_begun():
    p = place("purge_not_begun")
    r = repo(p / "r")
    w = worktree(r, "w")
    write(w / "shut/x"), (w / "shut").chmod(0o555)
    t = answer(p, "remove", "w", "--force")["removed"]
    held = in_trash(t)
    subprocess.run(["/usr/bin/chflags", "uchg", held / "shut"], check=True)
    try:
        assert t["id"] in answer(p, "trash", "--purge", "--days", "0", code=1)["error"]
    finally:
        subprocess.run(["/usr/bin/chflags", "nouchg", held / "shut"], check=True)
    answer(p, "restore", t["id"])
    same((w / "shut/x").read_text(), "x\n")


@check("live", "when git status fails, the reason that git gave is in the answer")
def status_fails():
    p = place("status_fails")
    r = repo(p / "r")
    write(r / ".gitattributes", "*.bin filter=lock\n"), write(r / "c.bin"), git(r, "add", "."), git(r, "commit", "-qm", "c")
    w = worktree(r, "w")
    git(r, "config", "filter.lock.clean", "false"), git(r, "config", "filter.lock.required", "true")
    write(w / "c.bin", "y\n")  # of the same size, or git does not ask the filter
    assert "clean filter 'lock' failed" in answer(p, "remove", "w", code=1)["error"]


@check("live", "a restore whose parent folder is no folder now changes nothing, and works once that is set right")
def parent_is_a_file():
    p = place("parent_is_a_file")
    r = repo(p / "r")
    w = worktree(r, "w", at=p / "own/deep/w")
    commit(w, "mine")
    t = answer(p, "remove", w, "--force")["removed"]
    (p / "own/deep").rmdir(), (p / "own").rmdir(), write(p / "own")
    before = files(r)
    assert str(p / "own") in answer(p, "restore", t["id"], code=1)["error"]
    same(files(r), before)
    (p / "own").unlink(), (p / "own").mkdir(0o555)
    assert str(p / "own") in answer(p, "restore", t["id"], code=1)["error"]
    same(files(r), before)
    (p / "own").chmod(0o755)
    same(answer(p, "restore", t["id"])["path"], str(w))


@check("live", "after cp -R each of the two in the trash can be named, and a path means the worktree that is there")
def both_copies():
    p = place("both_copies")
    r = repo(p / "r")
    w, live = worktree(r, "w"), worktree(r, "live")
    t = answer(p, "remove", "w")["removed"]
    subprocess.run(["/bin/cp", "-R", r, p / "copy"], check=True)
    for word in (t["id"], "w"):
        same(set(answer(p, "restore", word, code=1)["matches"]), {f"r/{t['id']}", f"copy/{t['id']}"}, word)
    same(answer(p, "restore", f"copy/{t['id']}")["path"], str(p / "copy/.github/worktrees/w"))
    same(answer(p, "restore", f"r/{t['id']}")["path"], str(w))
    same(answer(p, "remove", live)["removed"]["repo"], str(r))
    # Two repositories of one name need the whole path.
    t = answer(p, "remove", "r/w")["removed"]
    (p / "more").mkdir(), subprocess.run(["/bin/cp", "-R", r, p / "more/r"], check=True)
    long = {f"{r}/{t['id']}", f"{p}/more/r/{t['id']}"}
    same(set(answer(p, "restore", t["id"], code=1)["matches"]), long)
    for word in long:
        answer(p, "restore", word)


@check("live", "git's own fsmonitor daemon does not keep a worktree, and a removal stops it")
def fsmonitor():
    # The name of a socket has room for 103 letters. A longer path gives lsof only the name of the file, as git then goes to its folder.
    # The first is short only if the path of this clone has less than 50 letters, as on GitHub's Macs. Else both are long.
    for name in ("f", "f" * 80):
        p = place(name)
        r = repo(p / "r")
        w = worktree(r, "w")
        git(r, "config", "core.fsmonitor", "true"), git(w, "status")
        socket = r / ".git/worktrees/w/fsmonitor--daemon.ipc"
        try:
            assert not run_git_fails(w, "fsmonitor--daemon", "status"), "the fixture: no daemon"
            same(listed(p)[str(w)]["busy"], [], name)
            t = answer(p, "remove", "w")["removed"]
            assert not socket.exists(), "the daemon still runs"
            answer(p, "restore", t["id"])
        finally:
            for d in (r, w, *(in_trash(t) for t in answer(p, "trash")["trash"])):
                d.exists() and git(d, "fsmonitor--daemon", "stop", ok=False)


@check("live", "the edits that a stopped rebase put aside are named and come back from the trash, also after gc, in both of git's ways to rebase")
def rebase_autostash():
    p = place("rebase_autostash")
    r = repo(p / "r")
    git(r, "switch", "-qc", "other"), write(r / "b.txt", "theirs\n"), git(r, "commit", "-qam", "theirs"), git(r, "switch", "-q", "main")
    for way in ("merge", "apply"):
        w = worktree(r, way)
        write(w / "b.txt", "ours\n"), git(w, "commit", "-qam", "ours")
        write(w / "a.txt", "not committed\n")
        git(w, "rebase", "-q", f"--{way}", "--autostash", "other", ok=False)
        stash = (r / f".git/worktrees/{way}/rebase-{way}/autostash").read_text().strip()
        same(kinds(listed(p)[str(w)])["operation"], ["rebase", "rebase autostash"], way)
        t = answer(p, "remove", way, "--force")["removed"]
        attack(r)
        assert not run_git_fails(r, "cat-file", "-e", stash), f"{way}: git gc deleted what the rebase had put aside"
        answer(p, "restore", t["id"])
        git(w, "rebase", "--abort")
        same((w / "a.txt").read_text(), "not committed\n", way)


@check("live", "a repository in a cache folder is named by remove, clean and land, wherever it lies, and a cache without one is not")
def repository_in_cache():
    p = place("repository_in_cache")
    r = repo(p / "r")
    write(r / ".git/info/exclude", ".venv\n")
    ws = {n: worktree(r, n) for n in ("deep", "own", "plain")}
    for n, w in ws.items():
        commit(w, n), git(r, "merge", "-q", "--no-ff", "--no-edit", n), calm(w)
        write(w / "node_modules/x/y"), write(w / ".venv/lib/z")
    # As an editable install does it, and in a .venv that ignores itself.
    inside = {"deep": "deploy/target/a/b/pkg", "own": ".venv/src/pkg"}
    c = commit(repo(ws["deep"] / inside["deep"]), "mine")
    write(ws["own"] / ".venv/.gitignore", "*\n"), repo(ws["own"] / inside["own"])
    for n, at in inside.items():
        same(kinds(answer(p, "remove", n, code=1)), {"ignored": [at + "/"]})
        same(kinds(answer(p, "land", n, code=1)), {"ignored": [at + "/"]})
    for args in ((), ("--yes",)):
        doc = answer(p, "clean", *args)
        same({w["name"]: kinds(w) for w in doc["kept"]}, {n: {"ignored": [at + "/"]} for n, at in inside.items()})
        same([w["name"] for w in doc["finished"]], ["plain"])
    done = answer(p, "remove", "deep", "--force")
    same(kinds({"blockers": done["forced"]}), {"ignored": [inside["deep"] + "/"]})
    answer(p, "restore", done["removed"]["id"])
    same(git(ws["deep"] / inside["deep"], "rev-parse", "HEAD"), c)
    # One that has a worktree elsewhere would break it by moving.
    outside = worktree(ws["deep"] / inside["deep"], "outside", at=p / "outside")
    same(kinds(answer(p, "remove", "deep", "--force", code=1))["nested"], [str(ws["deep"] / inside["deep"])])
    git(outside, "status")


@check("live", "a file that somebody writes between the last look and the move keeps the worktree, and with --force it is named")
def written_meanwhile():
    p = place("written_meanwhile")
    r = repo(p / "r")
    w = worktree(r, "w")
    commit(w, "mine"), git(r, "merge", "-q", "--no-ff", "--no-edit", "w"), calm(w)
    # An agent that stands elsewhere writes by absolute path, after git status has answered. ls-files comes after it.
    executable(p / "bin/git", f"""#!/bin/sh
case "$*" in *" ls-files -v "*) [ -e '{r}/.git/worktrees/w/locked' ] && echo x > '{w}/late' && echo x >> '{w}/a.txt';; esac
exec /usr/bin/git "$@"
""")
    env, late = {"PATH": f"{p}/bin:{lib.ENV['PATH']}"}, {"changed": ["a.txt"], "untracked": ["late"]}

    def again():
        (w / "late").unlink(), git(w, "restore", "a.txt")

    same(kinds(answer(p, "remove", "w", code=1, env=env)), late)
    same((git(w, "status", "--porcelain"), git(w, "branch", "--show-current")), (" M a.txt\n?? late", "w"), "put back")
    same((listed(p)[str(w)]["state"], answer(p, "trash")["trash"]), ("merged", []))
    again()
    same([kinds(k) for k in answer(p, "clean", "--yes", env=env)["kept"]], [late])
    again()
    write(w / "before")
    done = answer(p, "remove", "w", "--force", env=env)
    same(kinds({"blockers": done["forced"]}), {"changed": ["a.txt"], "untracked": ["before", "late"]})
    answer(p, "restore", done["removed"]["id"])
    same(git(w, "status", "--porcelain"), " M a.txt\n?? before\n?? late")


@check("live", "a commit that somebody makes between the last look and the move keeps the worktree and is named, also with --force")
def committed_meanwhile():
    p = place("committed_meanwhile")
    r = repo(p / "r")
    ws = {n: worktree(r, n, *more) for n, *more in (["detached", "--detach"], ["branch"], ["switched"])}
    # An agent that stands elsewhere commits by absolute path, after git has said which commits are only here. The last
    # one does it on a detached HEAD and goes back to its branch, so HEAD looks as before.
    executable(p / "bin/git", f"""#!/bin/sh
there() {{ /usr/bin/git -C "{r}/.github/worktrees/$NAME" -c user.name=t -c user.email=t@t "$@" > /dev/null 2>&1; }}
/usr/bin/git "$@"; code=$?
case "$*" in *" rev-list "*" --not --"*) if [ -e "{r}/.git/worktrees/$NAME/locked" ]; then
  [ $NAME = switched ] && there switch --detach
  there commit --allow-empty -m "late $$" && /usr/bin/git -C "{r}/.github/worktrees/$NAME" rev-parse HEAD > '{p}/made'
  [ $NAME = switched ] && there switch switched
fi;; esac
exit $code
""")
    for name, w in ws.items():
        env, made = {"PATH": f"{p}/bin:{lib.ENV['PATH']}", "NAME": name}, set()
        for force in ((), ("--force",)):
            (p / "made").unlink(missing_ok=True)
            doc = answer(p, "remove", name, *force, code=1, env=env)
            c = (p / "made").read_text().strip()
            assert c not in made, "the fixture"
            made.add(c)
            same(kinds(doc), {"commits": [c]}, (name, force))
            seen = {k: set(v) for k, v in kinds(listed(p)[str(w)]).items()}
            same((seen, answer(p, "trash")["trash"]), ({"commits": made}, []), (name, force))
            same((git(w, "branch", "--show-current"), git(r, "for-each-ref", "refs/wtt")), (name if name != "detached" else "", ""), (name, force))


@check("live", "a worktree with a file called HEAD and a folder called like its branch says which commits are only here, and can be removed")
def files_like_refs():
    p = place("files_like_refs")
    r = repo(p / "r")
    w = worktree(r, "named")
    write(w / "HEAD"), write(w / "refs/heads/named/x")
    git(w, "add", "."), git(w, "commit", "-qm", "named")
    c = git(w, "rev-parse", "--verify", "refs/heads/named")
    same(kinds(answer(p, "remove", "named", code=1)), {"commits": [c]})
    answer(p, "remove", "named", "--force")
    same((w.exists(), [t["path"] for t in answer(p, "trash")["trash"]]), (False, [str(w)]))


@check("live", "a commit with an old date in a worktree made just now does not make it look old to clean")
def old_date():
    p = place("old_date")
    r = repo(p / "r")
    w = worktree(r, "w")
    write(w / "x"), git(w, "add", "x"), git(w, "commit", "-qm", "x", env={"GIT_COMMITTER_DATE": "1700000000 +0000"})
    git(r, "merge", "-q", "--no-ff", "--no-edit", "w")
    assert " 1700000000 " in (r / ".git/worktrees/w/logs/HEAD").read_text().splitlines()[-1], "the fixture"
    same([kinds(k) for k in answer(p, "clean", "--yes")["kept"]], [{"recent": ["its HEAD moved 0 hours ago"]}])


@check("rule", "what went to the trash at a time that is still to come is not purged by its age")
def trashed_in_the_future():
    p = place("trashed_in_the_future")
    r = repo(p / "r")
    t = answer(p, "remove", worktree(r, "w"))["removed"]
    age(t, -400)
    same(answer(p, "remove", worktree(r, "x"))["purged"], [])
    same(answer(p, "trash", "--purge")["purged"], [])
    answer(p, "restore", t["id"])


@check("rule", "remove --force from inside a repository does not take a name that only another repository has")
def name_elsewhere():
    p = place("name_elsewhere")
    r, s = repo(p / "r"), repo(p / "s")
    mine, other = worktree(r, "mine"), worktree(s, "w", "-b", "feat/w")
    commit(other, "x")
    for cwd in (r, mine):
        for word in ("w", "feat/w"):
            doc = answer(p, "remove", word, "--force", code=1, cwd=cwd)
            assert "s/w" in doc["error"] and doc["matches"] == [str(other)], doc
    assert other.exists()
    # With the repository, by its path, from its own repository and from outside of all of them it is clear.
    for word, cwd in (("s/w", r), (other, r), ("../s/.github/worktrees/w", r), ("w", s), ("w", p)):
        answer(p, "restore", answer(p, "remove", word, "--force", cwd=cwd)["removed"]["id"])


@check("rule", "when git names a main but no commit of it, no branch counts as finished")
def main_without_commit():
    p = place("main_without_commit")
    r = repo(p / "r")
    w = worktree(r, "w")
    c = commit(w, "mine")
    executable(p / "bin/git", f"""#!/bin/sh
case "$*" in *"%(symref)"*) echo "refs/remotes/origin/HEAD {c} refs/remotes/origin/gone";; esac
exec /usr/bin/git "$@"
""")
    seen = listed(p, env={"PATH": f"{p}/bin:{lib.ENV['PATH']}"})[str(w)]
    same((seen["state"], seen["finished"], kinds(seen)), ("unknown", False, {"commits": [c]}))


@check("live", "new does not take a branch away when git did not say which commit it made it at")
def new_without_tip():
    p = place("new_without_tip")
    r = repo(p / "r")
    # Somebody commits to the new branch while git fails to make the worktree.
    executable(p / "bin/git", f"""#!/bin/sh
case "$*" in
  *" rev-parse --verify refs/heads/x") exit 1;;
  *" worktree add "*)
    c=$(/usr/bin/git -C '{r}' commit-tree -p main -m mine 'main^{{tree}}')
    /usr/bin/git -C '{r}' update-ref refs/heads/x $c; echo $c > '{p}/commit'; exit 1;;
esac
exec /usr/bin/git "$@"
""")
    doc = answer(p, "new", "x", code=1, cwd=r, env={"PATH": f"{p}/bin:{lib.ENV['PATH']}"})
    same(git(r, "rev-parse", "--verify", "-q", "refs/heads/x", ok=False), (p / "commit").read_text().strip())
    assert "the branch x stays" in doc["error"], doc


@check("live", "a lock that somebody sets right before the removal sets its own stays, with its reason, and so does the worktree")
def locked_meanwhile():
    p = place("locked_meanwhile")
    r = repo(p / "r")
    w = worktree(r, "w")
    before = files(w)
    executable(p / "bin/git", f"""#!/bin/sh
case "$*" in *" worktree lock --reason trash "*) /usr/bin/git -C '{r}' worktree lock --reason 'on a stick' '{w}';; esac
exec /usr/bin/git "$@"
""")
    for force in ((), ("--force",)):
        answer(p, "remove", "w", *force, code=1, env={"PATH": f"{p}/bin:{lib.ENV['PATH']}"})
        same(kinds(listed(p)[str(w)]), {"locked": ["on a stick"]}, force)
        same((files(w), trash(p)), (before, []), force)
        git(r, "worktree", "unlock", w)


@check("live", "a worktree that is reached through a link goes and comes back, and what lies beside it there stays, also at a purge")
def behind_a_link():
    p = place("behind_a_link")
    for name in ("folder", "worktree"):
        r, far = repo(p / name / "r"), p / name / "far"
        write(far / "mine/x"), write(far / "loose")
        link = r / ".github/worktrees"
        if name == "folder":  # all worktrees lie elsewhere
            link.parent.mkdir(), link.symlink_to(far)
            w = worktree(r, "w")
        else:  # somebody moved this one away and left a link
            w = worktree(r, "w")
            w.rename(far / "w"), w.symlink_to(far / "w")
            link = w
        write(w / "untracked")
        before, beside = files(w), files(far / "mine")
        t = answer(p / name, "remove", far / "w", "--force")["removed"]
        assert not (far / "w").exists() and link.is_symlink(), name
        same(answer(p / name, "restore", t["id"])["path"], str(far / "w"))
        same((files(w), git(w, "branch", "--show-current")), (before, "w"), name)
        t = answer(p / name, "remove", far / "w", "--force")["removed"]
        same([x["id"] for x in answer(p / name, "trash", "--purge", "--days", "0")["purged"]], [t["id"]])
        same((files(far / "mine"), (far / "loose").exists(), link.is_symlink()), (beside, True, True), name)


@check("live", "a removal that was cut off before the move is never purged, however old it is")
def cut_off_long_ago():
    p = place("cut_off_long_ago")
    r = repo(p / "r")
    w = worktree(r, "w")
    write(w / "untracked"), commit(w, "mine")
    want, cut = whole(r, w), Cut(p)
    calls = cut(p, "remove", "w", "--force")
    answer(p, "restore", trash(p)[0]["id"])
    cut(p, "remove", "w", "--force", at=next(i for i, c in enumerate(calls) if "worktree lock" in c) + 1, when="after")
    f = r / ".git/worktrees/w/locked"
    old = f.read_text()
    f.write_text(re.sub(r'"time":\d+', f'"time":{int(time.time()) - 60 * 86400}', old))
    assert f.read_text() != old and w.exists(), "the fixture"
    # By itself at the end of another removal, by its age, and with everything else.
    same(answer(p, "remove", worktree(r, "other"))["purged"], [])
    same(answer(p, "trash", "--purge")["purged"], [])
    assert str(w) not in [t["path"] for t in answer(p, "trash", "--purge", "--days", "0")["purged"]]
    same(answer(p, "restore", "w")["path"], str(w))
    back(want, r, w)
