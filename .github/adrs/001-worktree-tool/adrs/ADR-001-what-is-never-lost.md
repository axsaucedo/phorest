# ADR-001: what may never be lost

Status: proposed.

**The rule: nothing that exists only in a worktree goes away without being named first, and whatever goes away can be brought back for 14 days.**

git is no reference here. It deletes ignored files, hidden edits and detached commits in silence ([spike 1](../research/spikes/01-git-deletes.md)). So the rule is ours, it is written before the code, and a separate worker writes its checks.

## What counts as only here

Before a removal the tool looks for these. Each one found is a **blocker**, with a kind and the names.

| Kind | What | Can `--force` pass it? |
|---|---|---|
| `changed` | tracked files edited, staged, deleted or in conflict; a submodule that moved or is dirty | yes |
| `untracked` | files git does not know | yes |
| `ignored` | ignored files and folders that are not a known cache | yes |
| `hidden` | files flagged `skip-worktree` or `assume-unchanged` that are on disk | yes |
| `commits` | commits that no other branch, remote branch or tag has, unless the branch is finished | yes |
| `operation` | a rebase, merge, cherry-pick, revert or bisect in progress | yes |
| `busy` | a program of this user has its folder or an open file in it, the caller's own shell included | no |
| `locked` | the owner locked it | no |
| `nested` | another registered worktree lies inside it | no |
| `main` | it is the main checkout, or the branch is main | no |
| `missing` | the folder is gone, or something else is there now | no |
| `unknown` | a question above got no answer, for example `lsof` failed | no |

**Known caches** are folders, not links, that git ignores and that are named `target`, `node_modules`, `.venv` or `__pycache__`. They do not block. Everything else ignored counts as data. Nested files with these names inside another ignored folder do not matter: the outer folder is what is named.

## What a removal does

It never deletes. It moves the whole folder, caches included, into the trash and deletes the branch name. The trashed worktree stays registered with git, so `git gc` keeps its index, its commits and its reflog ([spike 4](../research/spikes/04-trash.md)).

- Checks run again right before the move, and the look for programs runs once more after it. If somebody came in between, the worktree goes back.
- The branch is deleted only if it still points at the commit that was checked.
- Every step can be stopped and run again. A process that dies leaves the worktree either where it was or restorable.
- A restore gives back files, modes, links, times, index, HEAD, branch and an operation in progress, identical. It overwrites nothing: if the path or the branch name is taken, it refuses.

## What is deleted for good

Only a purge deletes. It takes trash older than 14 days, and it runs at the end of `remove`, `clean` and `land`, or when asked. It says what it purged. Until then the tool shows how much disk the trash holds.

## Landing and updating

Both write into the main checkout, so the rule holds there too. They only fast-forward, with `--no-overwrite-ignore --no-autostash`. If any file in the way would change, tracked, untracked or ignored, they stop and main has not moved.

## Known limits, stated and not hidden

- An edit hidden by a clean filter and an empty folder are not named. They are in the trash.
- A program of another user, and an agent that works by absolute path from another folder, are not seen. The tool says "no program seen", never "not in use".
- Commits that only a branch's own reflog knows go when the branch goes, unless the worktree's HEAD reflog has them too. That one stays with the trash.
- `git reflog expire --expire=now --all`, run by hand, takes amended commits out of the trash as it does everywhere.
