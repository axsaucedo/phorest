# Safety

Scope: `src/facts.rs`, `src/effects.rs`, and the parts of `src/mainline.rs` that write into a main checkout

The promise of the tool: nothing that exists only in a worktree goes away without being named first, and whatever goes away can be brought back for 14 days. git is no reference here, since `git worktree remove` deletes ignored files, hidden edits and detached commits in silence. So the rule is our own, and `holdout/lost.py` and `holdout/generated.py` hold it against the program.

## A removal is stopped by blockers, and all of them are named

Before a removal `facts::blockers` looks for what is only in that worktree. Each one found has a kind and the names. `remove`, `clean`, `land` and the list ask the same function, so they cannot disagree.

| Kind | What | Can `--force` pass it? |
|---|---|---|
| `changed` | tracked files edited, staged, deleted or in conflict; a submodule that moved or is dirty | yes |
| `submodule` | a submodule that is set up here, or was and whose git folder is still there | yes |
| `untracked` | files git does not know | yes |
| `ignored` | ignored files and folders that are not a known cache, and a repository inside a cache | yes |
| `hidden` | files flagged `skip-worktree` or `assume-unchanged` that are on disk | yes |
| `commits` | commits that no other local branch, no tag and not the main of `origin` has, unless the branch is finished; commits left on a detached HEAD count | yes |
| `operation` | a rebase, am, merge, cherry-pick, revert or bisect in progress, or edits that a merge or a rebase put aside with autostash | yes |
| `busy` | a program of this user has its folder or an open file in it, the shell of the caller included | no |
| `locked` | somebody locked it with `git worktree lock` | no |
| `nested` | another worktree lies inside it, also one of a repository that phorest does not know, or a repository that has worktrees elsewhere | no |
| `main` | it is the main checkout, or the branch is main | no |
| `other-disk` | it is not on the disk of the git folder, so it cannot be moved in one step | no |
| `missing` | the folder is gone, or something else is there now | no |
| `unknown` | a question above got no answer, for example `lsof` failed | no |
| `recent` | only for `clean`: the reflog of its HEAD changed in the last 24 hours | not asked by `remove` |

Why: `--force` passes only what the trash can keep. A program that runs, and a question without an answer, cannot be kept.

A worktree inside is known by its `.git` file, which leads to a git folder outside. One whose git folder cannot be read now counts too.

## Other remote branches do not make commits safe

A commit counts as kept elsewhere only if another local branch, a tag or the main of `origin` has it. A pushed but unmerged branch still needs `--force`.

Why: the local copy of a remote branch stays after the branch is deleted there, so it proves nothing.

## Known caches do not block, and go to the trash with the rest

A folder that git ignores and that is named `target`, `node_modules`, `.venv` or `__pycache__` is no blocker, wherever it lies. A repository inside one is, since an editable install clones into `.venv/src` and somebody may have committed there. `remove`, `clean` and `land` look for that. `phorest list` does not, because a cache can hold a hundred thousand files, so a worktree can look free in the list and be refused. Everything else ignored is data. The whole folder moves to the trash, caches included.

Why: one rule without exceptions is simpler and safer than deleting caches at once. The price is that disk is freed 14 days late, or at once with `phorest trash --purge --days 0`.

## A removal moves, and never deletes

`effects.rs` moves the folder to `worktree-trash/ID` in the common git folder and deletes the branch name. The worktree stays registered with git and locked, and the lock reason says how to put it back, so `git gc` keeps its index, commits and reflog. There is no state of our own.

- The checks run again right before the move, and the look for programs, for new commits and for files that are only here once more after it. If somebody came in, committed or wrote something in between, the worktree goes back. With `--force` such a file is named with the others, and a program or a commit still brings it back.
- The branch is deleted only if it still points at the commit that was checked and no other worktree has it.
- The reflog of the branch is copied into the git folder of the worktree first, since git deletes it with the branch and a restored branch would otherwise no longer count as finished.
- The old path is kept relative to the repository, so a repository that was moved or copied restores into itself.
- A repository in the reftable format is refused.

Why: a move within one disk is one step that either happened or did not, and a restore is the same step back. In reftable a restore would not be exact.

## A restore gives back everything and overwrites nothing

`phorest restore ID` gives back files, modes, links, times, index, HEAD, branch, the reflog of the branch and an operation in progress. If anything is at the path, even an empty folder, or the branch name is taken, it refuses.

## A cut-off removal is live and can be finished either way

Trash is a worktree with our lock reason whose folder lies in `worktree-trash/`. One with our reason anywhere else is a removal or restore that was cut off: it is listed, `remove` runs every check again, and `restore` takes its name in place of an ID.

Why: every step can be stopped and run again, so a process that dies leaves the worktree where it was or restorable.

## Only a purge deletes, and only in the trash

A purge takes trash older than 14 days. It runs at the end of `remove`, `clean` and `land` in the repositories they touched, and `phorest trash --purge [--days N]` runs it everywhere. It says what it purged. What a program still uses is not purged, nor what holds a worktree of another repository, however deep it lies, and nothing is when `lsof` gives no answer.

## clean waits 24 hours

`clean` keeps a finished worktree whose HEAD moved in the last 24 hours, as kind `recent`. `remove` does not wait.

The time is the newest date in the reflog of its HEAD, and not the time of that file, since `git gc` writes the file again.

Why: an agent that works in a worktree by absolute path, without standing in it, cannot be seen.

## Main only moves forward, and never over a file

`land` and `update` write into the main checkout only by fast-forward, with `--no-overwrite-ignore --no-autostash`. If any file in the way would change, tracked, untracked or ignored, they stop and main has not moved.

## Ctrl-C cannot cut a git that writes main or removes a worktree

A git that changes files runs in a session of its own (`mainline::apart`), so Ctrl-C at the terminal does not reach it. Before `land` moves main, Ctrl-C leaves everything as it was. During that step git finishes writing main, then `land` stops with exit 1, names the commit and leaves the worktree. A second `land` finds the branch merged and only removes it. A fetch is stopped from inside when a signal comes.

Why: a git that dies while it writes files leaves half of them. The price is that a slow filter or a post-merge hook in that one step cannot be stopped with Ctrl-C.

## Known limits

- A commit made with an old `GIT_COMMITTER_DATE` in a worktree older than a day does not count as a move for `clean`. The worktree is still only taken when it is finished and nothing blocks.
- The 14 days go by the clock of the machine. If it jumps ahead, the next removal purges what looks old enough. What was removed at a time that is still to come is kept.
- The trash lies in the git folder. Whoever deletes the repository deletes its trash too, also that of worktrees outside of it, and a new clone has none.
- An edit hidden by a clean filter and an empty folder are not named. They are in the trash.
- A program of another user is not seen. The tool says "no program seen", never "not in use".
- Commits that only the reflog of a branch knows go when the branch goes, unless the HEAD reflog of the worktree has them too.
- A forced removal that is killed before it answers has not named what it forced. The worktree is in the trash all the same.
- A folder taken out of the trash by hand loses its index and reflogs at the purge.
- A bare repository inside a worktree, with worktrees elsewhere, is not seen.
- If a repository is copied with `cp -R`, a trashed worktree that lived outside of it can restore to the place of the original.
- If git itself is killed with a signal while it writes the files of main, its `index.lock` stays and landing refuses until somebody clears it.
- A worktree of another repository is not found when it lies in a clone that itself lies in the worktree.
- A clone made with `git init --separate-git-dir` counts as `untracked` or `ignored`. Its commits lie elsewhere and stay, its files go to the trash.
