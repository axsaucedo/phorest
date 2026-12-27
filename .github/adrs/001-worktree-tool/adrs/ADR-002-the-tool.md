# ADR-002: the tool

Status: approved.

`wtt` is one Rust program that runs the installed `git`, `lsof` and `du`, and `ph ls --json` if `PH_SOCK` is set, and keeps no state of its own. Everything it knows is read from git at each start. It never links a git library, never pushes, never touches the owner's git settings, and never edits a shell file.

## Where it looks

`WTT_ROOT` holds folders separated by colons, `~/Programming` if it is not set. The tool walks them, stops at a folder that holds a `.git` folder, and skips links and known caches. The repository of the current folder is added if it lies elsewhere. Bare repositories are found through the current folder only. The trash is never listed as a worktree.

`WTT_JOBS` limits the parallel git calls; the default is the number of cores.

## Which main

The branch that `origin/HEAD` names if it resolves, else `main`, else `master`, else unknown. Of the local and the `origin` one, the one that contains the other is asked; if they have diverged, both must say yes. With an unknown main nothing is finished. All refs are asked by full name.

## Finished

The `state` of a worktree's branch is one of:

- `main`: it is main.
- `new`: every commit is in main and the branch's reflog has no commit, so there is no sign that it had its own.
- `merged`: the tip is in main's history and the branch's reflog has a commit. Not being on main's first-parent line is no proof: a branch made from an already merged one is not on it either.
- `squashed`: not in main's history, but the reflog knows where the branch started, it has commits and a tree of its own since, and `git merge-tree` against main gives exactly main's tree, both with git's merge base and with the start of the branch as the base. Rebased work counts here too. It runs with a temporary object folder and with merge drivers off, so nothing is written and nothing is fooled.
- `open`: none of these. A conflict or an error counts as open.
- `unknown`: main is unknown.
- `detached`: no branch.

During a rebase or bisect git shows no branch. The tool shows the one the operation began on, and the state is `open`.

**Finished** means `merged` or `squashed`. A merge that main reverted later is still `merged`: main's history holds the commits. The rule misses squashed work whose lines main changed again ([spike 2](../research/spikes/02-finished.md)). A miss costs a removal by name, a false yes could cost work.

## Commands

Every command takes `--json`. Exit 0 is done, 1 is refused or failed, 2 is wrong usage. With `--json` exactly one JSON document goes to stdout, and a failure is `{"error": TEXT}` plus the fields below. A value that could not be found out is `null`, never 0 or empty.

Options may stand before or after the words, and `--` ends them. Wrong usage with `--json` is a JSON document too. All times are Unix seconds.

A WORKTREE is a folder name, a branch, `REPO/NAME` or a path, exact. In names and branches letter case counts; in a path the file system decides, as it does for `cd`. The path may be relative, end in a slash or lead through a link; a folder inside a worktree is not the worktree. If several match, the command refuses and lists them. From inside a repository `remove --force` refuses a name or a branch that only another repository has, and says the `REPO/NAME` that takes it. Only `go` takes a part of a name.

| Command | What it does | JSON |
|---|---|---|
| `wtt list [--all] [--size] [--repo PATH]` | every linked worktree; `--all` adds the main checkouts | `{"worktrees": [W]}` |
| `wtt new NAME [--repo PATH]` | brings main up to date, makes the branch NAME from it, in `.github/worktrees/NAME` of the main checkout; adds that folder to `.git/info/exclude` if nothing ignores it; refuses, and leaves nothing behind, if a branch NAME exists here or on `origin` or if anything is at the path | `{"path", "branch", "update"}`; `update` is a `result` of `wtt update` |
| `wtt go PART` | prints the path of the one that matches: the exact name, branch or `REPO/NAME` of any worktree first, main checkouts too; else a part of `REPO/NAME` or branch in any case, where a main checkout counts only when no linked worktree matches. It takes no path, so the answer does not depend on the current folder | `{"path"}`, or `{"error", "matches": [PATH]}` |
| `wtt diff WORKTREE [--patch]` | commits and files changed since the branch left main, uncommitted and untracked included; `base` is the merge base, `status` is git's letter, `?` for untracked files, each one named, and `R` with the new path for a rename, and `added` and `deleted` are null for a binary file; `--patch` adds a field `patch` | `{"base", "commits": [{"commit", "subject"}], "files": [{"path", "status", "added", "deleted"}]}` |
| `wtt remove WORKTREE [--force]` | moves it to the trash and deletes the branch | `{"removed": T, "forced": [B], "purged": [T]}`, or `{"error", "blockers": [B]}` |
| `wtt clean [--yes]` | lists the finished ones without blockers; with `--yes` removes them, each checked again | `{"finished": [W], "kept": [W], "removed": [T], "purged": [T]}`; `kept` are finished ones with blockers, `recent` among them |
| `wtt update [--repo PATH]` | fetches and fast-forwards main in every repository | `{"repos": [{"repo", "main", "result", "detail"}]}`; `result` is `updated`, `current`, `ahead`, `no-remote`, `unreachable`, `diverged` or `blocked`; the last three give exit 1 |
| `wtt land WORKTREE` | brings main up to date, merges the branch with a merge commit, removes the worktree | `{"commit", "removed": T, "purged": [T]}`; `commit` is also there when only the removal failed. A `merged` one is only removed and `commit` is null. A `squashed`, `new`, `detached` or `unknown` one is refused with the reason. A blocked one gives `{"error", "blockers"}` |
| `wtt trash [--purge [--days N]]` | lists the trash; purges what is older than N days, 14 if not said. N is a whole number from 0; `--days` without `--purge` is wrong usage | `{"trash": [T], "purged": [T]}` |
| `wtt restore ID` | puts it back where it was; for a cut-off removal the worktree's name will do. A copy of a repository has the same IDs, so `REPO/ID` works too, also with the whole path of the repository | `{"path", "branch"}` |
| `wtt shell` | prints a zsh function, so that `wtt go` and the screen can change the folder | |
| `wtt` | the screen | |

**W** is `{"repo", "name", "path", "branch", "head", "main_checkout", "state", "finished", "committed", "ahead", "behind", "changed", "untracked", "ignored", "busy", "blockers", "size"}`. `repo` is the main checkout's path. `name` is the path below `.github/worktrees/` if it lies there, else the folder's name, and for a main checkout the repository's name. `committed` is the time of the last commit in Unix seconds. `ahead` and `behind` are against main, the local one if the two have diverged. `changed`, `untracked` and `ignored` are counts of entries as `git status` gives them, known caches left out. `busy` is a list of `{"pid", "program", "pane"}`; `pane` is the ph pane or null. `size` is bytes on disk as `du` counts them, and null without `--size`.
**B** is `{"kind", "names": [TEXT]}`, kinds as in ADR-001; `recent` appears only in `kept` of `clean`. **T** is `{"id", "repo", "path", "branch", "head", "time", "size"}`; `path` is where it was, and `size` is null outside `wtt trash`.

## Landing

The merge commit is made with `git merge-tree` and `git commit-tree`, and main is fast-forwarded to it ([spike 7](../research/spikes/07-landing.md)). A conflict is known before anything is touched. The commit is signed if the settings say so. The hooks `pre-merge-commit` and `commit-msg` do not run; the tool says so if the repository has one. Everything that would block the removal, but `commits`, stops the landing first. If main is checked out nowhere, `git fetch . COMMIT:refs/heads/main` moves it, never `update-ref`: git then refuses when a rebase holds main, and that is `blocked`. The same goes for updating. Running it again after a crash goes on where it stopped: the branch is `merged` by then and is only removed.

## Updating main, and new

A fetch has a time limit of 30 seconds and may not ask for a password. When a remote cannot be reached, `new` and `land` go on with the last known state and say so. When main has diverged or its checkout blocks the fast-forward, they stop.

## The screen

A list in the look described below, drawn with `crossterm`, no framework. It shows names at once and fills in the rest as answers arrive, sizes last. `j`/`k`, the arrows and `C-j`/`C-k` move, as in ph. `/` filters as you type. Enter always leaves and goes to the selected worktree. Escape ends the typing and keeps the filter, a second one clears it, and with no filter it leaves. `d` shows the diff, `n` new, `x` remove, `c` clean, `l` land, `u` update, `t` trash, where Enter restores, `?` shows the keys, `q` or Escape leaves. Anything that changes something asks with `y` first and shows what it will do. There is no force on the screen, and a refusal shows each kind and its names.

- `j` and `k` stop at the ends.
- `n` asks for a name. Enter ends the name, then it says what it will do and `y` does it, in the repository of the selected row, or of the current folder if there is no row. The screen stays, with the new worktree selected.
- `c` and `u` are for every repository, as the commands are.
- In a panel or a question, Escape closes it, and `q` too where no text is typed. Any key but `y` answers no.
- After an action the list is read again. If a worktree has gone meanwhile, Enter on it says so and stays.
- `q` ends with exit 0 and prints nothing, Ctrl-C with 130, SIGTERM with 143. The terminal is given back each time.

It draws on the terminal and prints only the chosen path to stdout.

## The look

Everything `wtt` draws for a person has phactory's purple neon look, on the screen and in the text of every command. The numbers below are copied from phactory's `src/draw.rs` and `src/look.rs` on 2026-12-24; `src/look.rs` here is their only home.

- **Plain means plain.** With `--json`, when the stream it goes to, stdout or stderr, is not a terminal, or when `NO_COLOR` is set and not empty, there is not one escape sequence and nothing moves. The text is the same but for the frame around it.
- **What glows** is the line and title of the frame, the selected row, the names of what a person can act on, and the count that matters. In a ph pane (`PH_PANE` is set) it is drawn in exactly `(184, 44, 255)`, and a ground under it in `(55, 13, 77)`. ph and its shader turn those into light. We send no other colour within 10 of them.
- **Outside of ph** the same things turn through purple `(168, 112, 255)`, blue `(0, 176, 255)` and hot pink `(255, 94, 135)` by their place, `(x + y) / 56` of a turn, on a ground of the leading purple at 30%.
- **States of agents** keep phactory's marks and colours: `◐` working (79, 163, 255), `▲` blocked (251, 183, 41), `●` done (41, 201, 121), `○` idle (138, 138, 138), `✕` error (255, 92, 92), `?` unknown (180, 140, 255). A worktree's own state uses the same meaning: green for finished, amber for a blocker, red for an error, and nothing else is ever green, amber or red.
- **Space.** Thin lines with round corners, a title in the line with a blank on each side, one blank between the line and the text, no blank rows. Second things are dim grey, not smaller.
- **Motion,** on the screen only. The selection, a panel that opens and a number that changes go from where they were to where they go in 200 ms along `1 - (1 - t)^4`. The state changes at once and the drawing follows: no key waits. A working agent's mark turns. When nothing moves, nothing is drawn.

A check reads the exact colours from a pseudo terminal, inside and outside of ph, and that plain output has none. How it looks is for the owner to judge.

## Left out

Staging, rebase, conflict resolution, a commit graph, push, hooks of our own, settings files, bare repositories beyond the current one, submodules as repositories of their own.
