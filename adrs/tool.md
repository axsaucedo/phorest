# The tool

Scope: `src/main.rs`, `src/git.rs`, `src/facts.rs`, `src/mainline.rs`, `src/screen.rs`, `src/look.rs`, `Cargo.toml`

`phorest` is one Rust program of about 5,000 lines. It reads everything from git at each start and keeps nothing between two runs. It runs on macOS; Linux is not tried.

## It runs the installed programs and links no git library

`src/git.rs` starts `git`, `lsof` and `du`, and `ph ls --json` when `PH_SOCK` is set. The crates are `crossterm`, `serde`, `serde_json` and `libc`; `FORBIDDEN.md` lists what may not be added.

Why: the tool and the reference of its checks are the same git, so they cannot disagree about what a repository is. A read drops the git variables and settings of the caller that could change an answer.

## It never pushes, and never edits settings or shell files

No command pushes. `phorest shell` prints a zsh function that the user puts into their own `.zshrc` with `eval "$(phorest shell)"`, so that `phorest go` and Enter on the screen can change the folder.

## Where it looks

`PHOREST_ROOT` holds folders separated by colons, `~/Programming` if it is not set. The tool walks them, stops at a folder that holds a `.git` folder, and skips links and known caches. The repository of the current folder is added. `PHOREST_JOBS` limits the parallel git calls.

## Which branch is main

The branch that `origin/HEAD` names, else `main`, else `master`, else unknown. With an unknown main nothing is finished.

## Finished means merged or squashed

The `state` of a worktree is `main`, `new`, `merged`, `squashed`, `open`, `unknown` or `detached` (`src/facts.rs`).

- `merged`: the tip is in the history of main and the reflog of the branch has a commit of its own.
- `squashed`: not in the history of main, but `git merge-tree` of the branch against main gives exactly the tree of main, with both the merge base and the start of the branch as the base. Rebased work counts too.
- A merge that main reverted later is still `merged`.

Why: a miss costs a removal by name, a false yes could cost work. So the rule misses squashed work whose lines main changed again, and a conflict or an error counts as `open`.

## Every command takes --json and has three exit codes

Exit 0 is done, 1 is refused or failed, 2 is wrong usage. With `--json` exactly one JSON document goes to stdout, and a failure is `{"error": TEXT}` with the blockers or matches. A value that could not be found out is `null`, never 0 or empty. `phorest --help` lists the commands, and `src/main.rs` holds the types that are written.

A worktree is named by its folder name, branch, `REPO/NAME` or path, exact. If several match, the command refuses and lists them. From inside a repository `remove --force` refuses a name or a branch that only another repository has, and says the `REPO/NAME` that takes it. Only `go` takes a part of a name.

## New worktrees live in .github/worktrees

`phorest new NAME` brings main up to date and makes the branch NAME from it in `.github/worktrees/NAME` of the main checkout. It adds that folder to `.git/info/exclude` if nothing ignores it, and refuses if the branch exists here or on `origin`.

## A landing is a merge commit made before anything is touched

`land` makes the merge commit with `git merge-tree` and `git commit-tree`, fast-forwards main to it, and removes the worktree. A conflict is known before anything changes. Everything that would block the removal, but `commits`, stops the landing first. The hooks `pre-merge-commit` and `commit-msg` do not run, and the tool says so if the repository has one. Run again after a stop, it goes on: the branch is `merged` by then and is only removed.

Why: plain `git merge --no-ff` overwrites ignored files in the main checkout.

## A fetch has 30 seconds and may not ask

When a remote cannot be reached, `new` and `land` go on with the last known state and say so. When main has diverged or its checkout blocks the fast-forward, they stop.

## The screen changes things only through the commands

`src/screen.rs` draws one list with `crossterm` and no framework. Every change runs a command of the same program with `--json`, so the screen cannot do what a command would refuse. Anything that changes something shows what it will do and waits for `y`. There is no force on the screen. It reads the list again after each action, and not by itself. `?` shows the keys, which `KEYS` in `src/screen.rs` holds.

## The look is phactory's, and plain means plain

Everything drawn for a person follows the look of phactory (ph), a terminal multiplexer for agents; `src/look.rs` is the only home of its numbers.

- With `--json`, in a pipe, or with `NO_COLOR` set there is not one escape sequence and no frame.
- In a ph pane (`PH_PANE` is set) what glows is drawn in exactly two colours, which the shader of ph turns into light. Outside of ph the same things turn through purple, blue and hot pink by their place.
- Green is only for finished, amber only for a blocker, red only for an error.
- On the screen a selection, a panel and a number move to their place in 200 ms. The state changes at once and the drawing follows, so no key waits.

## Left out on purpose

Staging, rebase, conflict resolution, a commit graph, push, hooks of our own, settings files, bare repositories beyond the current one, and submodules as repositories of their own.
