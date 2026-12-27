# ADR-001: what may never be lost

Status: approved.

**The rule: nothing that exists only in a worktree goes away without being named first, and whatever goes away can be brought back for 14 days.**

git is no reference here. It deletes ignored files, hidden edits and detached commits in silence ([spike 1](../research/spikes/01-git-deletes.md)). So the rule is ours, it is written before the code, and a separate worker writes its checks.

## What counts as only here

Before a removal the tool looks for these. Each one found is a **blocker**, with a kind and the names. All that apply are named, also for a main checkout.

| Kind | What | Can `--force` pass it? |
|---|---|---|
| `changed` | tracked files edited, staged, deleted or in conflict; a submodule that moved or is dirty | yes |
| `submodule` | a submodule that is set up here, or was and whose git folder is still there, with its path: its own ignored files and unpushed commits show nowhere else | yes |
| `untracked` | files git does not know | yes |
| `ignored` | ignored files and folders that are not a known cache | yes |
| `hidden` | files flagged `skip-worktree` or `assume-unchanged` that are on disk | yes |
| `commits` | commits that no other local branch, no tag and not `origin`'s main has, unless the branch is finished. That includes commits left behind on a detached HEAD, which the HEAD reflog names, but not amended or rebased ones. Other remote branches do not count, since the local copy of one stays after it is deleted there | yes |
| `operation` | a rebase, am, merge, cherry-pick, revert or bisect in progress, or edits that a merge or a rebase put aside with autostash | yes |
| `busy` | a program of this user has its folder or an open file in it, the caller's own shell included, but not git's own fsmonitor daemon, which a removal stops | no |
| `locked` | the owner locked it | no |
| `nested` | another registered worktree lies inside it, or a repository that has worktrees elsewhere | no |
| `main` | it is the main checkout, or the branch is main | no |
| `other-disk` | it is not on the disk of the git folder, so it cannot be moved in one step | no |
| `missing` | the folder is gone, or something else is there now | no |
| `unknown` | a question above got no answer, for example `lsof` failed | no |
| `recent` | only for `clean`: the reflog of its HEAD changed in the last 24 hours, so an agent we cannot see may be between two commits | not asked by `remove` |

**Known caches** are folders, not links, that git ignores and that are named `target`, `node_modules`, `.venv` or `__pycache__`. They do not block. A repository inside one is named, as `ignored`, or as `nested` when it has worktrees elsewhere: an editable install clones into `.venv/src`, and somebody may have committed there. `remove`, `clean` and `land` look for that; `wtt list` does not, because a cache can hold a hundred thousand files. Everything else ignored counts as data. A `.venv` counts too when what ignores it is its own `.gitignore` with `*`. Such a folder inside another ignored folder does not matter: the outer folder is what is named.

## What a removal does

It never deletes. It moves the whole folder, caches included, into the trash, `worktree-trash/ID` in the common git folder, and deletes the branch name. What `--force` passed is named in the answer. The trashed worktree stays registered with git, so `git gc` keeps its index, its commits and its reflog, and what only private refs or an autostash hold is held by us ([spike 4](../research/spikes/04-trash.md)).

- Checks run again right before the move, and the look for programs and for files that are only here runs once more after it. If somebody came in or wrote something in between, the worktree goes back. With `--force` such a file is named with the others.
- The branch is deleted only if it still points at the commit that was checked and no other worktree has it by then.
- The old path is kept relative to the repository, so a repository that was moved or copied restores into itself and never into another one.
- A repository that keeps its refs in the reftable format is refused, since a restore there is not exact.
- Every step can be stopped and run again. A process that dies leaves the worktree either where it was or restorable.
- **Trash is a worktree with our lock reason whose folder lies in `worktree-trash/`.** One with our reason anywhere else is a removal or restore that was cut off. It is live and it is listed. `remove` runs every check again and writes a new time; `restore` takes its name in place of an ID, puts back what is missing and unlocks it. Our own reason is not the `locked` blocker.
- The branch's reflog is a file that git deletes with the branch, so it is copied into the worktree's git folder first. Without it a restored branch would no longer count as finished.
- A restore gives back files, modes, links, times, index, HEAD, branch, the branch's reflog and an operation in progress, identical. It overwrites nothing: if anything is at the path, even an empty folder, or if the branch name is taken by another commit, by another worktree, or by a branch that differs only in case, it refuses.

## What is deleted for good

Only a purge deletes, and only inside `worktree-trash/`. It takes trash older than 14 days and runs at the end of `remove`, `clean` and `land` in the repositories they touched. `wtt trash --purge` does it in every repository, and `--days N` there sets another age, 0 for everything. It says what it purged. What a program still uses is not purged, and neither is anything when `lsof` gives no answer. Until then the tool shows how much disk the trash holds.

## Landing and updating

Both write into the main checkout, so the rule holds there too. They only fast-forward, with `--no-overwrite-ignore --no-autostash`. If any file in the way would change, tracked, untracked or ignored, they stop and main has not moved.

## Known limits, stated and not hidden

- An edit hidden by a clean filter and an empty folder are not named. They are in the trash.
- A program of another user, and an agent that works by absolute path from another folder, are not seen. The tool says "no program seen", never "not in use".
- Commits that only a branch's own reflog knows go when the branch goes, unless the worktree's HEAD reflog has them too. That one stays with the trash.
- `clean` takes the time of the last move of a HEAD from its reflog. A commit made with an old `GIT_COMMITTER_DATE` in a worktree that is older than a day does not count as a move. The worktree is still only taken when it is finished and nothing blocks, and it is in the trash for 14 days.
- A forced removal that is killed before it answers has not named what it forced. The worktree is in the trash for 14 days all the same.
- The 14 days go by the clock of the machine. If it jumps ahead, the next removal purges what looks old enough. What was removed at a time that is still to come is kept.
- The trash lies in the git folder. Whoever deletes the repository deletes its trash too, also that of worktrees that lay outside of it, and a new clone has none.
- A folder that is taken out of the trash by hand, not with `wtt restore`, loses its index and reflogs at the purge.
- `git reflog expire --expire=now --all`, run by hand, takes amended commits out of the trash as it does everywhere.
