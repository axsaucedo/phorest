# Walkthrough

## What it is

`wtt` shows every git worktree of all your repositories in one place, and creates, enters, lands and clears them away. It is for somebody who runs many agents, each in a worktree of its own, and loses sight of which are finished. Its promise is that nothing that exists only in a worktree goes away without being named, and that what goes away can be brought back for 14 days. It is checked against `git`, `du` and `lsof` run live beside it: 166 checks, and 283 more by a worker who never saw the code.

## How it is built

![The parts of wtt: the screen runs the commands, which use three parts for moving main, removing and the facts. State lives only in the .git folder of each repository](docs/walkthrough/00-architecture.svg)

One Rust program of about 4,900 lines. The screen changes things only by running the commands of the same program with `--json`, so it cannot do what a command would refuse. The facts come from the installed programs at the moment you ask: `git`, `lsof` for who is inside, `du` for sizes. A removal and the list ask the same function, so they cannot disagree.

A removed worktree is not copied. Its folder moves into the `.git` folder of its repository, still registered with git and locked, and the lock says how to put it back.

There is no database, no settings file, no daemon and no cache. Nothing is ever pushed.

## Set up

All are on this Mac. In a ph pane, with zsh:

```sh
git clone https://github.com/axsaucedo/worktree-tool.git   # 3 seconds
cd worktree-tool
make setup build                 # 25 seconds, a minute or two the first time
sh docs/walkthrough/demo.sh      # 4 seconds
```

The last one makes three small repositories with eight worktrees in `tmp/demo`. Point this one shell at them:

```sh
export PATH="$PWD/target/release:$PATH" WTT_ROOT="$PWD/tmp/demo/Programming"
eval "$(wtt shell)"
cd "$WTT_ROOT/shop"
```

This lasts until you close the shell. Do the tour in its order, since each step goes on from the one before. To start over, leave the demo folder with `cd "$WTT_ROOT/../../.."`, run `demo.sh` again and go back in.

## Feature tour

Each picture is a rendering of the program's real output, typed into a real zsh by `docs/walkthrough/render.py`, and not a photograph of a window. It has the colours of a ph pane, without the light that the shader of ph adds. Most pictures call the demo folder `~`, so your paths are longer. Your hashes, IDs and process numbers differ, and your prompt does too.

### 1. See every worktree on one screen

You are in `shop`, in the demo.

```sh
wtt
```

![The screen: eight worktrees in three repositories, with branch, state, age, commits ahead and behind, size, and in amber what is only there](docs/walkthrough/01-screen.svg)
*`wtt`, in a terminal of 110 by 30.*

- **Right:** eight worktrees in three repositories. The names are there at once, sizes come last. `cart` is `merged`, and `login` is `squashed`: its commits are not in main, but its work is. Amber names what exists only there.
- **Broken:** `login` says `open`, a row stays without its facts, or the terminal is garbled after you leave with `q`.

### 2. Ask for the keys

On the screen, press `?`. Escape closes it. Move with `j` and `k` or the arrows and watch the bar glide.

![A panel over the dimmed list that names each key and what it does](docs/walkthrough/02-keys.svg)
*`?` on the screen, in a terminal of 110 by 30.*

- **Right:** the panel lies over the dimmed list, and the bar takes about 200 ms to its new row without making a key wait.
- **Broken:** a key in the panel does something else than it says, or something still moves when you do nothing.

### 3. Find one by typing

Still on the screen, type `/pay`.

![The list with only the payment worktree left, and the typed text in the title line](docs/walkthrough/03-filter.svg)
*`/pay` on the screen, in a terminal of 110 by 30.*

- **Right:** one of eight is left, and the strip at the bottom names the files and commits that exist only there.
- **Broken:** the row is missing, or the names at the bottom are not in that worktree.

### 4. Go there

Press Enter. The screen ends and your shell stands in that worktree.

```sh
git branch --show-current
```

![The shell says that it is on the branch feat/payment](docs/walkthrough/04-enter.svg)
*The shell after Enter on `payment`, in a terminal of 110 by 30.*

- **Right:** it says `feat/payment`.
- **Broken:** a path is printed and the folder has not changed. Then `eval "$(wtt shell)"` from the set up is missing in this shell.

### 5. See what a worktree changed

Run `wtt` again, move to `payment` and press `d`. Escape closes the panel.

![A panel with two commits, three files and their changes](docs/walkthrough/05-diff.svg)
*`d` on `payment`, in a terminal of 110 by 30.*

- **Right:** two commits and three files: one committed, one edited, one that git does not track yet. The list behind it says `busy`, because your own shell is in there now.
- **Broken:** `notes.md` is missing. It is untracked, and a plain `git diff` would not show it.

### 6. Be stopped from losing work

With `payment` selected, press `x`, then `y`. Then Escape and `q`.

![A panel that says payment stays where it is, and names the files, the commits and the programs in the way](docs/walkthrough/06-refused.svg)
*`x` and `y` on `payment`, in a terminal of 110 by 30.*

- **Right:** nothing is removed. It names the edit, the untracked file, the ignored `.env`, both commits, your shell, and the `wtt` you run in there. The question before `y` names them already.
- **Broken:** the worktree is gone, or one of these is not named. This is the promise of the tool, so it matters more than any other step.

### 7. The same list as text



```sh
wtt list --size
```

![The list of worktrees as a table in a frame, with sizes](docs/walkthrough/07-list.svg)
*`wtt list --size`, in a terminal of 110 by 30.*

- **Right:** the same rows as on the screen. `robot-arm` takes 38M, as `du -sh` says too.
- **Broken:** it differs from the screen.

### 8. Start new work



```sh
wtt new coupons
wtt go coup
git status
```

![wtt new prints the path of the new worktree, wtt go enters it, and git status is clean](docs/walkthrough/08-new.svg)
*The three commands, in a terminal of 110 by 30.*

- **Right:** a new worktree with a branch `coupons` from an up to date main, and you are in it.
- **Broken:** it lies outside of `.github/worktrees`, or `git -C $WTT_ROOT/shop status` shows a new folder.

### 9. Jump by a part of the name

From any repository into any other. The last command matches three on purpose.

```sh
wtt go dark
git branch --show-current
wtt go ar
```

![wtt go dark lands on dark-mode, and wtt go ar lists three matches](docs/walkthrough/09-go.svg)
*The three commands, in a terminal of 110 by 30.*

- **Right:** the first jumps from `shop` to a worktree of `site`. The last jumps nowhere and names the three.
- **Broken:** it picks one of several by itself.

### 10. Compare from anywhere

`--patch` adds the lines themselves.

```sh
wtt diff payment
```

![Two commits and three changed files of payment](docs/walkthrough/10-diff.svg)
*`wtt diff payment`, in a terminal of 110 by 30.*

- **Right:** the same commits and files as in step 5, though you stand in another repository.
- **Broken:** the numbers differ from step 5.

### 11. Never remove one with a program in it

A `sleep` plays the agent here.

```sh
(wtt go robot && exec sleep 600) &
wtt remove robot-arm --force
kill %1
```

![wtt remove refuses with --force too, because sleep is in the folder](docs/walkthrough/11-busy.svg)
*The three commands, in a terminal of 110 by 30.*

- **Right:** `--force` does not help, and it names `sleep` with its number.
- **Broken:** `robot-arm` is removed while the program runs.

### 12. Remove, and look into the trash



```sh
wtt remove payment
wtt remove payment --force
wtt trash
```

![The first removal is refused with four reasons, the second moves the worktree to the trash, and the trash lists it](docs/walkthrough/12-trash.svg)
*The three commands, in a terminal of 110 by 30.*

- **Right:** the first names four reasons. The second moves it and names again what is only there. The trash holds one.
- **Broken:** the first one removes it, or the last one is empty.

### 13. Get it back



```sh
wtt restore payment
git -C $WTT_ROOT/shop/.github/worktrees/payment status --short --ignored
```

![payment is back in its place, with its edit, its untracked file and its ignored file](docs/walkthrough/13-restore.svg)
*The two commands, in a terminal of 110 by 30.*

- **Right:** the edit, the untracked file and the ignored `.env` are all back, and so is the branch.
- **Broken:** one of the three lines is missing.

### 14. Clear away what is finished



```sh
wtt clean
wtt clean --yes
```

![wtt clean lists two worktrees that can go and one that is kept, and with --yes moves the two to the trash](docs/walkthrough/14-clean.svg)
*The two commands, in a terminal of 110 by 30.*

- **Right:** the first only shows. `cart` and `login` go, and `header` stays because somebody worked in it within the last 24 hours.
- **Broken:** the first one removes something, or an `open` one is on the list.

### 15. Bring main up to date everywhere



```sh
wtt update
```

![shop is current, site moved forward by one commit, factory is blocked by an edit in prices.txt](docs/walkthrough/15-update.svg)
*`wtt update`, in a terminal of 110 by 30.*

- **Right:** `site` moves by one commit. `factory` cannot, and it names the file whose edit is in the way. That edit is untouched.
- **Broken:** it says nothing about `factory`, or `work/factory/prices.txt` has lost the line `nuts 2`.

### 16. Land a branch



```sh
wtt land receipts
git -C $WTT_ROOT/shop --no-pager log --graph --oneline -5
```

![receipts is merged with a merge commit and moved to the trash, and git log shows the merge](docs/walkthrough/16-land.svg)
*The two commands, in a terminal of 110 by 30.*

- **Right:** a real merge commit on main, the worktree in the trash, and nothing pushed.
- **Broken:** the history is a straight line, or `origin/main` has moved too.

### 17. Feed it to a script

Every command takes `--json`.

```sh
wtt list --json | python3 -m json.tool | head -24
```

![The start of the list as JSON, one object for each worktree](docs/walkthrough/17-json.svg)
*The command, in a terminal of 110 by 30.*

- **Right:** plain JSON without a colour code, with `finished`, `busy` and `blockers` for each worktree.
- **Broken:** `json.tool` complains.

### 18. See the look outside of ph, and without it



```sh
(unset PH_PANE; wtt list)
NO_COLOR=1 wtt list
```

![The same list twice, first in turning purple, blue and pink, then as plain text without a frame](docs/walkthrough/18-colours.svg)
*The two commands, in a terminal of 110 by 30.*

- **Right:** the first turns through purple, blue and pink, for terminals without the shader of ph. The second has no colour and no frame, as in a pipe.
- **Broken:** the second one still has colour.

The keys `n`, `c`, `u`, `l` and `t` do steps 8 and 12 to 16 from the screen. Each says what it will do and waits for `y`. `l` is only there for a worktree with work to land. Escape closes a panel, and leaves the screen when none is open. When you are done, close the shell and delete the clone.

## Try it on your own things

It has never been run on your real repositories. Begin with what only reads. In a new shell, from the clone:

```sh
export PATH="$PWD/target/release:$PATH"
eval "$(wtt shell)"
wtt list
wtt clean
```

- **It reads** every repository below `~/Programming` and the one you stand in. It does not look for a repository inside another one, and does not show those without worktrees. Set `WTT_ROOT` to look in one folder only. Expect some seconds with many worktrees.
- **These two write nothing.** `clean` without `--yes` only shows what it would take and what it would keep.
- **Look for a mistake in `clean`:** is a worktree on the list to go whose work you still need? If so, stop there, that is a fault.
- **The first change:** `wtt remove NAME` on one finished worktree. It moves the folder into the `.git` folder of its repository and deletes the local branch. `wtt restore NAME` undoes both.
- **Until it is purged** a removed worktree still takes its disk space. After 14 days the next removal in that repository deletes it for good. `wtt trash --purge --days 0` does so at once, for every repository, and cannot be undone.
- `wtt update` reaches furthest: it fetches from the real remotes of every repository, also of those that `wtt list` does not show, and moves your local main forward. `wtt land` merges into your local main. No command undoes these two. Neither pushes.

## What is not there

- It is not tried with real network remotes, on Linux, with git-lfs or with real commit signing.
- The screen does not refresh by itself, and has no key for it. It reads again after each action.
- There is no force on the screen, on purpose.
- Repositories in git's reftable format are refused, since a restore there would not be exact.
- The hooks `pre-merge-commit` and `commit-msg` do not run when a branch lands. It says so if there is one.
- An agent that works in a worktree by absolute path, without standing in it, cannot be seen. That is why `clean` waits 24 hours.
- Agent states show only when it runs in ph. The checks use a stand-in for ph, so the marks beside a real agent are yours to see first.
- Only you can judge the look under ph's shader, and whether the motion feels right.

## If something looks wrong

`make test` runs all checks in about 20 minutes, and `make test ONLY=remove` only those whose name or description holds a word (the name of a file does not count). The checks are in `check/`, those of the separate worker in `holdout/` (`make holdout`). Read `.github/adrs/001-worktree-tool/adrs/ADR-001-what-is-never-lost.md` first: it says what counts as lost work and what stops a removal. After that, `src/facts.rs` decides what is in the way and `src/effects.rs` moves things.
