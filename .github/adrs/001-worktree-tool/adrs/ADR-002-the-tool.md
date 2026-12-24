# ADR-002: the tool

Status: proposed.

`wtt` is one Rust program that runs the installed `git`, `lsof` and `du`, and keeps no state of its own. Everything it knows is read from git at each start. It never links a git library, never pushes, never touches the owner's git settings, and never edits a shell file.

## Where it looks

`WTT_ROOT` holds folders separated by colons, `~/Programming` if it is not set. The tool walks them, stops at a folder that holds a `.git` folder, and skips links and known caches. The repository of the current folder is added if it lies elsewhere. Bare repositories are found through the current folder only. The trash is never listed as a worktree.

`WTT_JOBS` limits the parallel git calls; the default is the number of cores.

## Which main

The branch that `origin/HEAD` names if it resolves, else `main`, else `master`, else unknown. Of the local and the `origin` one, the one that contains the other is asked; if they have diverged, the local one. With an unknown main nothing is finished. All refs are asked by full name.

## Finished

The `state` of a worktree's branch is one of:

- `main`: it is main.
- `new`: every commit is in main and there is no sign that the branch had its own.
- `merged`: the tip is in main's history and the branch had commits of its own. That is so when the tip is not on main's first-parent line, or when the branch's reflog has a commit.
- `squashed`: not in main's history, but the reflog knows where the branch started, it has commits and a tree of its own since, and `git merge-tree` against main gives exactly main's tree, both with git's merge base and with the start of the branch as the base. Rebased work counts here too. It runs with a temporary object folder and with merge drivers off, so nothing is written and nothing is fooled.
- `open`: none of these. A conflict or an error counts as open.
- `unknown`: main is unknown.
- `detached`: no branch.

**Finished** means `merged` or `squashed`. A merge that main reverted later is still `merged`: main's history holds the commits. The rule misses squashed work whose lines main changed again ([spike 2](../research/spikes/02-finished.md)). A miss costs a removal by name, a false yes could cost work.

## Commands

Every command takes `--json`. Exit 0 is done, 1 is refused or failed, 2 is wrong usage. With `--json` exactly one JSON document goes to stdout, and a failure is `{"error": TEXT}` plus the fields below. A value that could not be found out is `null`, never 0 or empty.

A WORKTREE is a folder name, a branch, `REPO/NAME` or a path, exact. If several match, the command refuses and lists them. Only `go` takes a part of a name.

| Command | What it does | JSON |
|---|---|---|
| `wtt list [--all] [--size] [--repo PATH]` | every linked worktree; `--all` adds the main checkouts | `{"worktrees": [W]}` |
| `wtt new NAME [--repo PATH]` | brings main up to date, makes the branch NAME from it, in `.github/worktrees/NAME` of the main checkout; adds that folder to `.git/info/exclude` if nothing ignores it | `{"path", "branch", "update"}` |
| `wtt go PART` | prints the path of the one that matches: exact name or branch first, else a part of `REPO/NAME` or branch, any case | `{"path"}`, or `{"error", "matches": [PATH]}` |
| `wtt diff WORKTREE [--patch]` | commits and files changed since the branch left main, uncommitted and untracked included | `{"base", "commits": [{"commit", "subject"}], "files": [{"path", "status", "added", "deleted"}]}` |
| `wtt remove WORKTREE [--force]` | moves it to the trash and deletes the branch | `{"removed": T, "purged": [T]}`, or `{"error", "blockers": [B]}` |
| `wtt clean [--yes]` | lists the finished ones without blockers; with `--yes` removes them, each checked again | `{"finished": [W], "kept": [W], "removed": [T], "purged": [T]}`; `kept` are finished ones with blockers |
| `wtt update [--repo PATH]` | fetches and fast-forwards main in every repository | `{"repos": [{"repo", "main", "result", "detail"}]}`; `result` is `updated`, `current`, `ahead`, `no-remote`, `unreachable`, `diverged` or `blocked`; the last three give exit 1 |
| `wtt land WORKTREE` | brings main up to date, merges the branch with a merge commit, removes the worktree | `{"commit", "removed": T, "purged": [T]}`; `commit` is also there when only the removal failed |
| `wtt trash [--purge [--days N]]` | lists the trash; purges what is older than N days, 14 if not said | `{"trash": [T], "purged": [T]}` |
| `wtt restore ID` | puts it back where it was | `{"path", "branch"}` |
| `wtt shell zsh\|bash` | prints a shell function, so that `wtt go` and the screen can change the folder | |
| `wtt` | the screen | |

**W** is `{"repo", "name", "path", "branch", "head", "main_checkout", "state", "finished", "committed", "ahead", "behind", "changed", "untracked", "ignored", "busy", "blockers", "size"}`. `repo` is the main checkout's path. `committed` is the time of the last commit in Unix seconds. `ahead` and `behind` are against main. `changed`, `untracked` and `ignored` are counts of entries as `git status` gives them, known caches left out. `busy` is a list of `{"pid", "program", "pane"}`; `pane` is the ph pane or null. `size` is bytes on disk as `du` counts them, and null without `--size`.
**B** is `{"kind", "names": [TEXT]}`, kinds as in ADR-001. **T** is `{"id", "repo", "path", "branch", "head", "time"}`.

## Landing

The merge commit is made with `git merge-tree` and `git commit-tree`, and main is fast-forwarded to it ([spike 7](../research/spikes/07-landing.md)). A conflict is known before anything is touched. The commit is signed if the settings say so. The hooks `pre-merge-commit` and `commit-msg` do not run; the tool says so if the repository has one. Everything that would block the removal, but `commits`, stops the landing first. A branch that is `new` is not landed. Running it again after a crash goes on where it stopped.

## Updating main, and new

A fetch has a time limit of 30 seconds and may not ask for a password. When a remote cannot be reached, `new` and `land` go on with the last known state and say so. When main has diverged or its checkout blocks the fast-forward, they stop.

## The screen

A plain list drawn with `crossterm`, no framework. It shows names at once and fills in the rest as answers arrive. `j`/`k`, the arrows and `C-j`/`C-k` move, as in ph. `/` filters, Enter leaves and goes to the worktree, `d` shows the diff, `n` new, `x` remove, `c` clean, `l` land, `u` update, `s` sizes, `t` trash, where Enter restores, `r` reads again, `?` shows the keys, `q` or Escape leaves. Anything that changes something asks with `y` first and shows what it will do. There is no force on the screen.

It draws on the terminal and prints only the chosen path to stdout.

## Left out

Staging, rebase, conflict resolution, a commit graph, push, hooks of our own, settings files, bare repositories beyond the current one, submodules as repositories of their own.
