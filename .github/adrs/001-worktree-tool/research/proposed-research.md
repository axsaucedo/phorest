# Proposed research

Status: proposed.

## The question

What is the smallest tool that shows, makes, lands, removes and restores worktrees across all repositories, and can never lose work? The portfolio page gives 14 intents and claims about git. This round checks the claims that version 1 rests on, each with a throwaway script, before anything is decided.

## What exists

Worktrunk covers most of the list for one repository at a time. We read how it decides that a branch is finished and what it does with ignored files, and copy no code. lazygit's worktree scenarios and git's own `t2400` to `t2407` are used as a list of situations.

## Spikes

Each is one script in `spikes/` with a short note beside it: the hypothesis, the command, the output, the verdict. Everything runs on throwaway repositories under `./tmp`, with `HOME` and `GIT_CONFIG_GLOBAL` pointed there.

**Round 1, the reference (gate).** Is git right where we use it?

1. **What git deletes in silence.** `git worktree remove` with modified, staged, untracked and ignored files, an ignored folder, a stash, commits on a detached HEAD, a rebase in progress, a submodule, a nested repository, a locked worktree. For each: refused or removed, and what is gone afterwards.
2. **What "finished" means.** Merge commit, fast-forward, squash, rebase, cherry-pick, squash with main moved on since, squash then the same lines changed again on main, a revert on main, and a branch just made with no commits of its own. For each, what `git branch --merged`, `git merge-tree --write-tree` and `git cherry` say, against what we built by hand. The new branch with no commits is the case we fear: git calls it merged.
3. **Facts.** Do `git worktree list --porcelain -z`, `git status --porcelain=v2 -z --ignored` and `git rev-list --count` give right answers for odd names (space, newline, unicode), detached, bare, missing and locked worktrees, no remote, no upstream, main called something else?

**Round 1, the effects.**

4. **Trash and restore.** Move the folder aside, keep the commit, put it back. Do index, staged changes, ignored files, modes, links, times, a rebase in progress and a detached HEAD come back? Which is simplest: `git worktree move` to a trash folder, or a plain rename plus `git worktree repair`?
5. **In use.** What does `lsof` see (a shell's folder, an open file, another user's process), how long does it take, and how does it fail? What does `ph ls --json` add?
6. **Speed.** The time to list about 170 repositories with 160 worktrees with parallel git calls, measured on generated ones, and what `du` costs. The owner's own are only read, with `GIT_OPTIONAL_LOCKS=0`, and only totals are written down.

## Done when

Each spike has a verdict, `round-1-findings.md` says what held and what broke, and `FORBIDDEN.md` is filled in. A second round runs only for a question that would change an ADR.
