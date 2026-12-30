# Checks

Scope: `check/`, `holdout/`, `FORBIDDEN.md`, `Makefile`

The checks are Python programs that drive the built `phorest` from outside and share no code with `src/`. They use the standard library, plus `pyte` to read the screen.

## Two sets, written apart

`check/` holds the checks that are written with the code. `holdout/` holds checks written from what the tool promises, by somebody who does not read `src/`. Whoever builds a feature does not read or edit `holdout/` while building it, and the holdouts for a feature are written first.

Why: checks written beside the code share its blind spots.

`make test-all` runs both and counts them against what the files hold, so none can be left out unseen. The check that measures time, `ALONE` in `check/run.py`, runs last and alone.

## Every check says where its answer comes from

`check/lib.py` registers each check with a source: `live` (git, du, lsof or zsh run at that moment), `recorded`, `published` (a specification) or `rule` (our own words). `make test` prints the count of each.

Why: a check whose answer is our own rule proves only that the code does what we wrote.

## A check never leaves its own folder

Every check works on throwaway repositories under `tmp/` of the clone, with its own `HOME` and git settings and an environment built from nothing, so no variable of the caller can point at a real repository and ph is never reached. `lib.run` refuses a folder outside of it.

## Facts are asked in another way, effects are compared with a twin

A fact is compared with git asked differently than the tool asks it. An effect runs on twins: `phorest` in one repository, plain git in the other, then refs, trees, index and files are compared.

## Nothing lost is a generated check

`holdout/generated.py` builds worktrees with random mixes of what `safety.md` lists, runs random commands, and hashes everything before and after. Every file and commit must be in place, named in a refusal, or back after a restore. The seed is printed.

## The screen is checked on a real pseudo terminal

`check/screen.py` types into a pseudo terminal and reads the cells from `pyte`, exact colours included. The checks for Ctrl-C in `check/mainline.py` type it into such a terminal too, since a signal to `phorest` alone does not reach git as a terminal does. These checks are timed, so a failure of `screen_motion` by a few milliseconds under load is run again alone before it counts.

## Checks are never weakened

A check is not weakened, skipped or deleted to make it pass. One that is wrong is changed with the reason in the commit.

## Forbidden dependencies

`FORBIDDEN.md` lists the crates that may not be used: git libraries, other worktree tools, trash and process crates. `make lint` fails if one is in `Cargo.lock`.

Why: what they do is what this project is for.

## Not checked

Real network remotes, Linux, git-lfs, real gpg or ssh signing, a repository of another user, and a real ph pane with its shader.
