# Proposed research

Status: approved 2026-12-24 by the orchestrator, after a separate worker reviewed it and its fixes were made.

## The question

What is the smallest tool that shows, makes, lands, removes and restores worktrees across all repositories, and can never lose work? The project starts from 14 intents and from claims about git. This round checks the claims that version 1 rests on, each with a throwaway script, before anything is decided.

## What exists

Worktrunk covers most of the list for one repository at a time. We read how it decides that a branch is finished and what it does with ignored files, and copy no code. lazygit's worktree scenarios and git's own `t2400` to `t2407` are used as a list of situations.

## Spikes

Each is one script in `spikes/` with a short note beside it: the hypothesis, the command, the output, the verdict. Everything runs on throwaway repositories under `./tmp`, with `HOME` and `GIT_CONFIG_GLOBAL` pointed there. `./tmp` is inside this repository, so a broken fixture could reach the real one: every script unsets inherited `GIT_*` variables and sets `GIT_CEILING_DIRECTORIES` and `GIT_CONFIG_NOSYSTEM=1`.

**Round 1, the reference (gate).** Is git right where we use it?

1. **What git deletes in silence.** `git worktree remove` with modified, staged, untracked and ignored files, an ignored folder, a stash, commits on a detached HEAD, a rebase in progress, a submodule, a nested repository, a locked worktree. Also edits hidden from status by `skip-worktree`, `assume-unchanged` and `status.showUntrackedFiles=no`. For each: refused or removed, and what is gone afterwards.
2. **What "finished" means.** Merge commit, fast-forward, squash, rebase, cherry-pick, squash with main moved on since, squash then the same lines changed again on main, a revert on main, and a branch just made with no commits of its own. For each, what `git branch --merged`, `git merge-tree --write-tree` and `git cherry` say, against what we built by hand. The new branch with no commits is the case we fear: git calls it merged. Say which main is meant: stale local, `origin/main`, or local with unpushed commits. A conflict or an error counts as not finished.
3. **Facts.** Do `git worktree list --porcelain -z`, `git status --porcelain=v2 -z --ignored` and `git rev-list --count` give right answers for odd names (space, newline, unicode), detached, bare, missing and locked worktrees, no remote, no upstream, main called something else?

   Limited to parsing, missing worktrees and finding main. The build's live checks cover the rest.

**Round 1, the effects.**

4. **Trash and restore.** Move the folder aside, keep the commit, put it back. Do index, staged changes, ignored files, modes, links, times, a rebase in progress and a detached HEAD come back? Which is simplest: `git worktree move` to a trash folder, or a plain rename plus `git worktree repair`? Before restoring, attack the trash: `git worktree prune`, `git gc --prune=now`, and a new worktree with the same branch name and path.
5. **In use.** What does `lsof` see (a shell's folder, an open file, another user's process), how long does it take, and how does it fail? What does `ph ls --json` add? Tell "nothing found" from "lsof failed", resolve links in paths, and look at an agent that edits by absolute path from another folder.
6. **Speed.** The time to list about 170 repositories with 160 worktrees with parallel git calls, measured on generated ones, on this loaded machine. The owner's own are only read, with `GIT_OPTIONAL_LOCKS=0`, and only totals are written down. `merge-tree --write-tree` writes objects, so it never runs there.
7. **Landing and updating.** `git merge` and a fast-forward overwrite ignored files that the incoming commits track: is that so, and what stops it? Also a dirty main checkout, main checked out elsewhere or nowhere, a conflict, and a failure between the merge and the removal.

## Done when

Each spike has a verdict, `round-1-findings.md` says what held and what broke, and `FORBIDDEN.md` is filled in. A second round runs only for a question that would change an ADR.
