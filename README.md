# worktree-tool

`wtt` shows every git worktree of every repository in one place, creates and enters them, lands them, and clears away the finished ones. Nothing that exists only in a worktree goes away without being named, and what goes away can be brought back for 14 days.

```sh
make setup build
./target/release/wtt          # the screen, ? shows the keys
./target/release/wtt --help   # the commands
```

For `wtt go` and Enter on the screen to change the folder, put the program on your PATH and this into your `.zshrc`:

```sh
eval "$(wtt shell)"
```

It looks for repositories in `~/Programming`, or in the folders that `WTT_ROOT` names. Every command takes `--json`. It runs on a Mac with the git and lsof that are there; Linux is not tried.

`WALKTHROUGH.md` is a tour of every feature on throwaway repositories, with pictures.

## What it does with your work

- `remove`, `clean` and `land` stop when something would be lost or a program or an agent is in the worktree, and say what it is. `remove --force` goes on past what the trash can keep, never past a program that runs.
- A removed worktree moves to the trash in its repository's git folder, with its edits, ignored files and branch. `wtt restore ID` puts it back as it was. After 14 days the next removal in that repository deletes it for good, or `wtt trash --purge` does. Until then it still takes its disk space.
- Finished means merged, or squashed into main. `clean` shows the list and removes nothing without `--yes`.
- `land` makes the merge commit that git would make. Nothing is ever pushed.

## Working on it

`make test` runs the checks, `make lint` the rest, `make` lists all targets. This repository is built by an autonomous run, one of a set exploring software factories. `RUN.md` is the brief, `REPORT.md` says how it went, `DECISIONS.md` what was chosen in the owner's place, and the design record is under `.github/adrs/001-worktree-tool/`.
