"""What an adversarial review found: sequences of real events after which the promise of ADR-001 does not hold."""

import os
import subprocess

import lib
from effects import attack, files, run_git_fails
from lib import answer, check, commit, git, kinds, listed, place, repo, same, worktree, write, wtt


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
