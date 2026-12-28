# Spike 2: what "finished" means

**Hypothesis.** `git merge-tree --write-tree main <branch>` giving main's own tree tells that a branch is finished, also after a squash, and the reflog tells a new branch from a fast-forwarded one.

**Rerun.** `python3 .github/adrs/001-worktree-tool/research/spikes/02-finished.py`. One to three minutes on the loaded machine, one git process at a time, git 2.54.0.

## Cases

The second column is what we built by hand. "merge-tree equals main" lets git pick the merge base. "from the branch's start" gives the commit where the branch was made as the merge base.

| Case | Is the work in main? | branch --merged | merge-tree equals main | git cherry | whole diff as one patch | merge-tree from the branch's start | commits in the reflog | our rule | |
|---|---|---|---|---|---|---|---|---|---|
| merge commit | yes | yes | yes | nothing listed | no | yes | yes | finished | right |
| fast-forward | yes | yes | yes | nothing listed | no | yes | yes | finished | right |
| squash | yes | no | yes | 2 missing | yes | yes | yes | finished | right |
| squash, main moved on in another file | yes | no | yes | 2 missing | yes | yes | yes | finished | right |
| squash, same lines changed again on main | yes | no | conflict | 2 missing | yes | conflict | yes | not finished | missed |
| rebase merge, main had moved | yes | no | yes | all in | no | yes | yes | finished | right |
| rebase merge, same lines changed again | yes | no | conflict | all in | no | conflict | yes | not finished | missed |
| one of two commits cherry-picked | no | no | no | 1 missing | no | no | yes | not finished | right |
| not merged | no | no | no | 2 missing | no | no | yes | not finished | right |
| squash, then more work on the branch | no | no | no | 3 missing | no | no | yes | not finished | right |
| squash, then reverted on main | no | no | no | 2 missing | yes | no | yes | not finished | right |
| merge commit, then reverted on main | no | yes | yes | nothing listed | no | no | yes | not finished | right |
| fast-forward, then reverted on main | no | yes | yes | nothing listed | no | no | yes | not finished | right |
| new branch, no commits | no work | yes | yes | nothing listed | no | no change | no | not finished | right |
| new branch, no commits, main moved on | no work | yes | yes | nothing listed | no | no change | no | not finished | right |
| only an empty commit | no | no | yes | 1 missing | no | no change | yes | not finished | right |
| work and its own revert on the branch | no | no | yes | 4 missing | no | no change | yes | not finished | right |
| same change made on main by someone else | yes | no | yes | all in | yes | yes | yes | finished | right |
| work on main under the same lines, conflict | no | no | conflict | 1 missing | no | conflict | yes | not finished | right |
| no shared history | no | no | error | 1 missing | error | no start | yes | not finished | right |
| branch only deletes lines main also deleted | yes | no | yes | all in | yes | yes | yes | finished | right |
| main reset back after the merge | no | no | no | 2 missing | no | no | yes | not finished | right |
| squash took only part of the branch | no | no | no | 2 missing | yes | no | yes | not finished | right |
| merge commit, same lines changed again | yes | yes | yes | nothing listed | no | conflict | yes | not finished | missed |
| merge commit, reverted, same lines changed again | no | yes | yes | nothing listed | no | conflict | yes | not finished | right |
| merge commit, only one file reverted | no | yes | yes | nothing listed | no | no | yes | not finished | right |
| rebase merge, then reverted on main | no | no | no | all in | no | no | yes | not finished | right |
| new branch, no commits, fast-forwarded to a later main | no work | yes | yes | nothing listed | no | yes | no | not finished | right |
| main merged into the branch, then squash | yes | no | yes | 2 missing | yes | yes | yes | finished | right |
| branch rebased on main, then fast-forward | yes | yes | yes | nothing listed | no | yes | yes | finished | right |
| made from an unmerged branch, only its own commit picked | no | no | no | 1 missing | no | yes | yes | not finished | right |
| merge driver that always keeps main's side | no | no | conflict | 1 missing | no | conflict | yes | not finished | right |

## Verdict

**The hypothesis is half right.** merge-tree finds squash and rebase merges that `git branch --merged` misses. Alone it also says yes for a new branch, an empty commit, work that the branch itself took back, and a merge that main later reverted.

**The rule with no false positive in these cases.** All three must hold, and a conflict, an error or a missing answer counts as no:

1. The reflog of `refs/heads/<branch>` still ends in `branch: Created from`, and has an entry that starts with `commit`. The commit of that last line is START, and its tree differs from the branch's tree.
2. `git merge-tree --write-tree --no-messages <main> <branch>` prints main's tree.
3. `git merge-tree --write-tree --no-messages --merge-base=START <main> <branch>` prints main's tree too.

Each one is needed. Without 1, a new branch that was fast-forwarded to a later main is finished. Without 2, a branch made from an unmerged branch is finished once its own commit is picked, and the inherited commits are lost. Without 3, a merge that main reverted is finished, because git then takes the branch itself as the base and sees nothing to add.

**What it misses:** a landed branch whose lines main changed again later. That is a conflict, for squash, rebase and merge commit alike. It also misses a branch with no reflog or a reflog that lost its first line, and work committed on a detached HEAD before the branch was made. By the same logic it misses a branch made from a remote branch with no local commit since, which we did not run.

We expect the merge commit miss to be common in a repository that lands with merge commits. There the commits themselves are safe, because `git merge-base --is-ancestor <branch> <main>` proves that main holds them. Our proposal: show such a branch as "merged", let a removal by name go ahead without force, and keep it out of the bulk clean-up. That needs the `commit` entry from 1 as well, or a new branch counts as merged. The ADR has to decide this.

**git cherry** is no help. It lists nothing for a new branch, misses every squash of two commits, and says "all in" for a rebase merge that was reverted. **One patch for the whole diff** says yes for a squash that was reverted.

## A new branch and the reflog

- made from another branch: commits no, merge-tree no, from start no change; reflog: branch: Created from feat
- made, then main fast-forwarded into it: commits no, merge-tree yes, from start yes; reflog: merge main: Fast-forward / branch: Created from main
- made, then reset to a later main: commits no, merge-tree yes, from start yes; reflog: reset: moving to main / branch: Created from main
- made in a worktree with -b: commits no, merge-tree yes, from start no change; reflog: branch: Created from main
- renamed after work: commits yes, merge-tree no, from start no; reflog: Branch: renamed refs/heads/b2 to refs/heads/b / Branch: renamed refs/heads/b to refs/heads/b2 / commit: w.txt: w / branch: Created from main
- reflog deleted: commits no, merge-tree yes, from start no start; reflog: 
- made by git switch -c from work committed detached: commits no, merge-tree yes, from start no change; reflog: branch: Created from HEAD

A new branch and a fast-forwarded one can be told apart: the first has only its `Created from` line, the second has `commit` lines too. The reflog is a local file whose entries expire, after 90 days by default, so a missing line means "not finished" and never "finished".

## Which main

- main: {'merged': False, 'merge-tree': 'no', 'cherry': '2 missing', 'patch': 'no', 'from start': 'no', 'own': 'yes'}
- origin/main: {'merged': True, 'merge-tree': 'yes', 'cherry': 'nothing listed', 'patch': 'no', 'from start': 'yes', 'own': 'yes'}
- main is ancestor of origin/main: yes
- git branch -d feat, no upstream: 1 error: the branch 'feat' is not fully merged
- git branch -d of an unmerged branch that is only pushed to its upstream: 0 Deleted branch feat (was 53b8682).

A stale local main gives a miss, not a false positive. The rule we propose: when one of local main and `origin/main` contains the other, ask the one that is ahead. When they have diverged, both must say yes. Only the stale case was run, not the diverged one.

`git branch -d` is not a safe check. It deleted a branch that was in no main, because it was in its own upstream. It also refused one that was merged on origin.

## merge-tree without writing into the repository

- plain: answer no before and yes after a squash, new files in .git 2, objects in the spare folder 0
- with a temporary object folder: answer no before and yes after a squash, new files in .git 0, objects in the spare folder 2

**It works.** The answer is the same and the repository gets no new file:

```sh
GIT_OBJECT_DIRECTORY=<temp> GIT_ALTERNATE_OBJECT_DIRECTORIES=<common dir>/objects git merge-tree --write-tree --no-messages <main> <branch>
```

So merge-tree can run on repositories that must only be read. A partial clone, which may fetch missing objects, was not tried.

## Merge drivers

A merge driver in the settings that keeps main's side makes merge-tree say yes for unmerged work. It was a false positive in an earlier run. The script now lists `merge.*.driver` and passes `-c merge.<name>.driver=false` for each, so a driver ends in a conflict and the answer is "not finished". The table shows the result with that in place.

## What Worktrunk checks (read, not run)

From https://worktrunk.dev/remove/ and https://worktrunk.dev/faq/, in our words, read through a tool that summarises pages. It deletes the branch when any one of six tests passes, tried in this order: the branch is at the same commit as the default branch; it is an ancestor of the target; its changes since the merge base are empty; both trees are the same; a simulated merge changes nothing in the target; its whole diff matches one commit on the target. The target is the default branch, or its upstream when that is strictly ahead. The search through main's history has a limit.

Any one is enough there, and we need all of ours. From our table we infer, without running Worktrunk, that a new branch, a reverted merge and a reverted squash count as finished there.

The same pages say that removal refuses modified and untracked files, that a forced one first saves them in a ref without the ignored files, that a locked worktree is kept even with force, and that worktrees nested in the removed folder are deleted with it. It also refuses when the folder no longer holds the registered worktree. That last check is worth having, see spike 3.

## What it means for the tool

- Use full names, `refs/heads/<branch>`. A tag with the same name wins otherwise, see spike 3.
- Work that is not committed is a separate question. Spike 1 answers it, and clean-up needs both.
