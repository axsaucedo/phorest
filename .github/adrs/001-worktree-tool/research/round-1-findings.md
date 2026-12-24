# Round 1 findings

Seven spikes, each with a script and a note in [spikes](spikes/). The gate was: is git right where we use it? **For facts, yes, with `-z` and full ref names. For deletion and for "finished", no.** So those two are our own rules, and ADR-001 states them.

**Held**

- Squash merges are found by `git merge-tree --write-tree`, and it can run without writing into the repository.
- A removed worktree can be kept and restored identically, with git's own files as the only record: registered, locked, inside the git folder.
- One `lsof` call shows who sits in any worktree, in about half a second.
- Finding every repository by walking takes 0.15 s, so no index is needed.

**Broke**

- `git worktree remove` deletes ignored files, hidden edits and the only refs to detached commits, with exit 0. The page named only the first.
- `merge-tree` alone calls a reverted merge, an empty commit and a new branch finished.
- `git merge --no-ff` overwrites ignored files in main's checkout, and `--no-overwrite-ignore` does nothing for it. It works for a fast-forward, so landing makes the merge commit first and then fast-forwards.
- `git branch -d` deletes a branch that is in no main if its upstream has it.
- The page's 170 repositories and 158 worktrees are 151 and 167 today. A full list takes seconds, not an instant, so the screen has to fill in.

**Not seen by anything**

An edit hidden by a clean filter, an agent that works by absolute path from another folder, other users' processes. The trash is the protection there, not a check.

No second round: no open question would change an ADR.
