# Spike 4: trash and restore

**Hypothesis.** A worktree can be moved aside and put back exactly, and git itself can hold everything the trash needs.

**Run.** `python3 04-trash.py`, about one minute under heavy load. It makes its own repositories under `./tmp/trash` and deletes them.

**What is compared.** Every file and folder by SHA-256, mode, link target and mtime in nanoseconds. Also the raw index, HEAD, the rebase state, the branch, its settings, the stash, `git status --ignored` and the staged diff. The worktree holds staged content that exists only in the index, staged-then-edited files, untracked and ignored files, an empty folder, a nested repository, links, a dangling link, and an amended commit that only the reflog knows.

## Two ways to keep it

1. **Registered.** The worktree stays known to git, locked, with HEAD detached and the branch deleted.
2. **Unregistered.** We move git's private folder for the worktree aside too, and keep the commit with a ref of our own.

| Attack on the trash, then restore | 1: registered | 2: unregistered |
| --- | --- | --- |
| none, `git worktree prune`, `git clean -ffdx` | identical | branch settings lost |
| `git gc --prune=now` | identical | staged content lost, amended commit lost, branch settings lost |
| `git reflog expire --expire=now --all`, then gc | amended commit and stash lost | the same, and staged content lost |
| new worktree, same path and branch, removed again with `git branch -D` | branch settings lost | branch settings lost |

git counts the index, HEAD and reflog of a registered worktree as in use, so gc keeps what they name. It knows nothing of a private folder we moved. Way 2 loses its branch settings because it uses `git branch -D`. Way 1 uses `git update-ref -d`, which leaves them. The reflog attack destroys the stash with no trash involved, so that loss is git's own.

A bare rename without a lock is not safe: after `git worktree prune`, `git worktree repair` cannot bring it back. `git gc --prune=now --all` does not exist: exit 129.

## Dying between steps

The job is stopped after each step, then `prune` and `gc --prune=now` run, then the job is run again and the worktree restored. Trash after lock, rename, repair, detach, branch: identical, 5 of 5. Restore after branch, attach, rename, repair: identical, 4 of 4. This works because the lock comes first and every step looks before it acts. Death inside one git command was not tested.

## Awkward worktrees

| Case | Result |
| --- | --- |
| Rebase in progress | identical, and `git rebase --continue` then finishes on the branch |
| Rebase in the trash, branch wanted elsewhere | git refuses to check it out or delete it, and names the trash path |
| Submodule, `git worktree move` or `remove` | refused, exit 128 |
| Submodule, rename plus `git worktree repair` | restored identical. While in the trash, `git status` fails there |
| Locked by the user | `git worktree lock` fails with their reason, so nothing is touched |
| Restore, path taken | our own check refuses |
| Restore, branch name taken by newer work | `update-ref` with an all-zero old value refuses, trash intact |

## Where it lives

| Place | Repository status | After `git clean -ffdx` |
| --- | --- | --- |
| `.git/worktree-trash/` | clean | kept |
| `.github/worktrees/.trash/` | clean, only because the folder is ignored | deleted |
| `.worktree-trash/` | shows as untracked | deleted |

A rename needs one disk. A worktree on another disk than `.git` was not tested. The tool should compare the device numbers and refuse.

## Purge

| Case | Result |
| --- | --- |
| `git worktree remove -f -f` | works, one `-f` is not enough for a locked one |
| The same with a read-only folder inside | exit 255, files left, but no longer registered, so a second try fails |
| The same after the `.git` file is gone | exit 128 |
| `chmod -R u+rwX`, delete the folder, then `git worktree remove -f -f` | works, also with the folder already missing |

**Verdict.** Holds, with way 1. Rename plus `git worktree repair` beats `git worktree move`, because it also takes submodules.

## What it means for the tool

No file of our own is needed. The lock reason holds the id, old path, branch and time, and `git worktree list --porcelain -z` reads it back.

Trash:

```sh
git worktree lock --reason 'trash {"id":..., "path":..., "branch":..., "time":...}' <path>
mkdir -p <common>/worktree-trash && mv <path> <common>/worktree-trash/<id>    # rename(2), never a copy
git worktree repair <trash>
# only when HEAD was on a branch:
git -C <trash> update-ref --no-deref HEAD <sha> <sha>
git update-ref -d refs/heads/<branch> <sha>
```

Restore, after checking that the old path is free:

```sh
git update-ref refs/heads/<branch> <sha> 0000000000000000000000000000000000000000
git -C <trash> symbolic-ref HEAD refs/heads/<branch>
mv <trash> <path>
git worktree repair <path>
git worktree unlock <path>
```

Purge, when the time in the lock reason is over 14 days old:

```sh
chmod -R u+rwX <trash> && rm -rf <trash>
git worktree remove -f -f <trash>
```

- Delete first and unregister last, so a purge that dies can be run again. Do not use `git worktree prune`, it would also drop other people's missing worktrees.
- After the purge the commits are unreachable unless another branch has them, and git's own gc deletes them later.
- The trash shows in plain `git worktree list`, as locked. That is the price of way 1.
- Branch settings stay after the branch is gone. A new branch with the same name inherits them. Purge can clear them if no such branch exists.
- The branch's own reflog goes with the branch. The reflog of the worktree's HEAD stays.
