# Architecture

These files are the architecture of this repository as it is now, one per area, and the single source of truth. A change that alters a decision edits its file in the same change, and git history is the log. Where a file and the code disagree, the code wins and the file is fixed in the same change.

phorest is one program, `wtt`, for many git worktrees at once: it lists the worktrees of every repository, says which are finished or blocked, makes, enters, lands and removes them, and keeps what it removes in a trash for 14 days.

| File | Covers |
|---|---|
| [safety.md](safety.md) | What may never be lost: what stops a removal, the trash, the restore, the purge, and what an interrupted command leaves. |
| [tool.md](tool.md) | The program: where it looks, when a branch is finished, the commands and their JSON, landing, the screen, the look. |
| [checks.md](checks.md) | How we know it works: the two sets of checks, where their answers come from, and the forbidden dependencies. |

## What runs

One short-lived process for each command, and one for the screen, which runs the commands of the same program with `--json`. There is no daemon, no database, no settings file and no cache. State lives only in the `.git` folder of each repository.

```mermaid
flowchart LR
  screen["the screen<br>src/screen.rs"] -- "--json" --> commands["the commands<br>src/main.rs"]
  commands --> mainline["moving main<br>src/mainline.rs"]
  commands --> effects["removing<br>src/effects.rs"]
  mainline -- land --> effects
  effects -- asks --> facts["the facts<br>src/facts.rs"]
  commands --> facts
  facts --> programs["git, lsof, du, ph<br>src/git.rs"]
  effects -- "moves the folder" --> state[".git of each repository:<br>worktrees, branches, worktree-trash/ID"]
```

`src/look.rs` draws all output for a person, for the commands and the screen alike.

## How to run it

It needs a Mac with git, zsh, Rust and uv. `make` lists the targets.

| Command | Does |
|---|---|
| `make setup` | fetches the crates, and installs into `.venv` what the checks read the screen with |
| `make build` | builds `target/release/wtt` |
| `make run` | opens the screen, or runs a command with `ARGS="list --size"` |
| `make test` | runs the checks in `check/`, or the matching ones with `ONLY=word` |
| `make holdout` | runs the checks in `holdout/` |
| `make lint` | formatting, clippy and `FORBIDDEN.md` |
| `make picture` | draws the screen in several states into `tmp/pictures` |
| `make walkthrough` | draws the pictures of `WALKTHROUGH.md` and the films of the README again |
| `make clean` | removes what was built |

## Repository map

| Path | Holds |
|---|---|
| `src/` | the program, seven files |
| `check/` | the checks, in Python, which drive the built program from outside |
| `holdout/` | more checks, written apart from the code |
| `docs/` | the films, and the pictures and scripts of the walkthrough |
| `WALKTHROUGH.md` | a tour of every feature on throwaway repositories |
| `FORBIDDEN.md` | the dependencies that may not be used |
| `.github/adrs/001-worktree-tool/` | the design record of version 1: research, spikes, the first ADRs, plan and learnings. It says why; these files say what is true today |
