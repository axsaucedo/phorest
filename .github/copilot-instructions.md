# Working in phorest

`phorest` is a program for many git worktrees at once: it lists the worktrees of every repository, says which are finished or blocked, and makes, enters, lands and removes them. What it removes goes to a trash and can be restored for 14 days. The repository, the program and the crate are called phorest, and the variables begin with `PHOREST_`.

## Architecture

- `adrs/` is the current architecture and the single source of truth. Read `adrs/README.md` first.
- A change that alters a decision updates its file in `adrs/` in the same change, and the commit or pull request names the file and decision.
- If `adrs/` disagrees with the code, the code wins: fix the file in the same change.
- `.github/adrs/001-worktree-tool/` is the design record of version 1. It is not edited.

## Parts

- `src/main.rs` - the commands and their JSON. `src/screen.rs` - the screen, which changes things only by running the commands with `--json`.
- `src/facts.rs` - what is finished and what is in the way of a removal. `src/effects.rs` - trash, restore, purge. `src/mainline.rs` - new, update, land.
- `src/git.rs` - runs git, lsof, du and ph. `src/look.rs` - everything drawn for a person.
- `check/` and `holdout/` - the checks, in Python, which drive the built program from outside.
- `docs/walkthrough/` - the demo world, and `render.py`, which draws the pictures of `WALKTHROUGH.md` and the films of `README.md`.

## Commands

Run everything through `make`, which lists the targets.

- `make setup` once, then `make build`.
- `make lint` and `make test ONLY=word` before a commit; `make test` and `make holdout` before a change to `src/` is done. `make test` takes about 20 minutes on a quiet machine and an hour on a busy one.
- `make walkthrough` after a change to what a command prints or the screen draws, in a clone whose path may be seen in the pictures.
- The checks of the screen are timed, so do not run them at low priority. One that fails by a few milliseconds under load is run again alone.

## Rules

- **Nothing is lost.** Nothing that exists only in a worktree goes away without being named first. A change to `src/facts.rs`, `src/effects.rs` or `src/mainline.rs` is read against `adrs/safety.md`.
- **Never run the tool or a check on a real repository.** Checks and trials use throwaway repositories under `tmp/` of the clone, as `check/lib.py` and `docs/walkthrough/demo.sh` make them.
- **Keep it simple.** The simplest thing that works. Fewer files and fewer lines win.
- **Checks come before features.** A feature arrives with checks that fail before it and pass after. A check drives the real program from outside and says where its answer comes from: `live`, `recorded`, `published` or `rule`.
- **Never weaken, skip or delete a check to make it pass.** If one is wrong, change it with the reason in the commit or the pull request.
- **Do not read or edit `holdout/`** while you build the feature it checks.
- **Dependencies.** `FORBIDDEN.md` lists what may not be used, and `make lint` enforces it.
- **Plain means plain.** Output with `--json`, in a pipe or with `NO_COLOR` has no escape sequence. Colours live only in `src/look.rs`.
- **Never change directory in a script that others share.** Use full paths or `git -C`.
- **Temporary files** go in `tmp/`, which git ignores.
- **Commits.** Small, one logical change each, with a conventional subject and a body that says why and how it was verified.
- **Writing.** Short plain sentences, present tense, straight quotes, no em-dashes, no emojis, no hard-wrapped Markdown. Code comments say why, not what.

## Agent instruction files

`.github/copilot-instructions.md` is the one real file. `CLAUDE.md` and `AGENTS.md` at the root are symlinks to it. Only ever edit the real file.
