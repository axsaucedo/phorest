# Learnings: research, effects

- 2026-12-24. `git gc --prune=now` deletes content that is staged but not committed when the worktree is no longer registered. A registered worktree in the trash keeps it.
- 2026-12-24. `git worktree remove -f -f` on a folder with a read-only folder inside fails half way: files stay, the registration is gone, and a second try says it is not a working tree.
- 2026-12-24. Rename plus `git worktree repair` moves worktrees with submodules, which `git worktree move` refuses.
- 2026-12-24. The lock reason of a worktree can carry all the trash needs to know, so the tool needs no state file.
- 2026-12-24. `lsof +D` exits with 1 also when it finds something. The exit code cannot tell in use, free or failed apart. The full list exits with 0 and always holds the caller.
- 2026-12-24. `lsof` and `ph ls --json` both miss an agent that sits in the main checkout and works in a worktree by absolute path. That is how this run's own workers work.
- 2026-12-24. A fixed wait of two seconds was too short under load and made two processes look invisible. Wait until each says it is ready.
- 2026-12-24. Status with all untracked and ignored files costs about 3% more than plain status on the owner's worktrees. There is no reason to use the plain one.
- 2026-12-24. 138 places under the owner's folder have a `.git` file, not a folder. Many worktrees live outside their repository, so the walk must not count them as repositories.
