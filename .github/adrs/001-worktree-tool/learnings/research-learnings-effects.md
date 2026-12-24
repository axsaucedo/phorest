# Learnings: research, effects

- 2026-12-24. `git gc --prune=now` deletes content that is staged but not committed when the worktree is no longer registered. A registered worktree in the trash keeps it.
- 2026-12-24. `git worktree remove -f -f` on a folder with a read-only folder inside fails half way: files stay, the registration is gone, and a second try says it is not a working tree.
- 2026-12-24. Rename plus `git worktree repair` moves worktrees with submodules, which `git worktree move` refuses.
- 2026-12-24. The lock reason of a worktree can carry all the trash needs to know, so the tool needs no state file.
