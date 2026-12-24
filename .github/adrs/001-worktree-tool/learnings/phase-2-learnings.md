# Learnings: phase 2

- 2026-12-24. `git worktree repair PATH` also looks at every other worktree of the repository and rewrites their `.git` files. A worktree of another repository that stands where one of ours was registered loses its `.git` file that way, and git says so only on stderr. `wtt` writes the two pointer files itself. A check runs the real `repair` to show the damage.
- 2026-12-24. `git gc` does not count `refs/worktree`, `refs/bisect` and `refs/rewritten` of a linked worktree. What only such a ref holds is deleted, also when the worktree is in its place. An entry in any reflog of that worktree does hold it, so the trash makes one, `refs/worktree/wtt`.
- 2026-12-24. With `core.logAllRefUpdates=false` a bisect loses its branch tip to `git gc` once the branch is deleted. A rebase does not, since gc reads its `orig-head`. The same entry covers both.
- 2026-12-24. `git gc` writes every reflog again. The file gets a new time and an entry without a message gets a tab. A time of the file alone would call every worktree `recent` after a gc.
- 2026-12-24. Detaching HEAD and attaching it again each add an entry to the reflog of HEAD, so that one comes back longer than it was. After a restore the worktree is `recent` for a day, and `clean --yes` leaves it alone. That is welcome.
- 2026-12-24. macOS refuses to rename a folder into another one when the folder itself has no write permission. Such a worktree is refused with the reason and nothing changes.
- 2026-12-24. rename(2) replaces an empty folder without a word. `renamex_np` with `RENAME_EXCL` does not.
- 2026-12-24. Creating a branch with `core.logAllRefUpdates=false` leaves no entry of its own, so the old reflog can be put back byte for byte.
- 2026-12-24. With `worktree.useRelativePaths` the `.git` file leads nowhere from the trash. It has to be written on the way in and on the way out, and its time and that of the root folder put back.
- 2026-12-24. On this Mac `/bin/sh` shows up as `bash` in `lsof`.
- 2026-12-24. Of the first failures of the new checks more were faults of the checks than of the product. The two that found faults of the product were the relative pointer and the restored path that lost its end on a narrow terminal.
