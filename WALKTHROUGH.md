# Walkthrough

## What it is

`wtt` shows every git worktree of all your repositories in one place, and creates, enters, lands and clears them away. It is for somebody who runs many agents, each in a worktree of its own, and loses sight of which are finished. Its promise is that nothing that exists only in a worktree goes away without being named, and that what goes away can be brought back for 14 days. It is checked against `git`, `du` and `lsof` run live beside it: 166 checks, and 283 more by a worker who never saw the code.

## How it is built

![The parts of wtt: the screen runs the commands, which use three parts for moving main, removing and the facts. State lives only in the .git folder of each repository](docs/walkthrough/00-architecture.svg)

One Rust program of about 4,900 lines. The screen changes things only by running the commands of the same program with `--json`, so it cannot do what a command would refuse. The facts come from the installed programs at the moment you ask: `git`, `lsof` for who is inside, `du` for sizes. A removal and the list ask the same function, so they cannot disagree.

A removed worktree is not copied. Its folder moves into the `.git` folder of its repository, still registered with git and locked, and the lock says how to put it back.

There is no database, no settings file, no daemon and no cache. Nothing is ever pushed.

## Set up

This uses the checkout that is on this Mac, `worktree-tool`. You need git, Rust (`cargo`) and `uv`, which are here. On another machine, run `git clone https://github.com/axsaucedo/worktree-tool.git` and put its path in the place of this one.

Every block below can be pasted into any zsh, in any folder. In a ph pane it shows the look of ph. This one builds the program in about 25 seconds, a minute or two the first time, and makes the demo in 4 seconds:

```sh
make -C worktree-tool setup build
sh docs/walkthrough/demo.sh
```

The demo is three small repositories with eight worktrees in `tmp/demo`. Each block of the tour begins with a line that points the shell at it:

```sh
source docs/walkthrough/demo.zsh
```

That line sets the `PATH`, `WTT_ROOT` and the function `wtt` for this shell only, and goes to `tmp/demo/Programming/shop`. Running it twice does no harm.

The tour changes the demo as it goes. To see a step once more as in its picture, make the demo anew:

```sh
sh docs/walkthrough/demo.sh
```

## Feature tour

Each picture is a rendering of the program's real output, typed into a real zsh by `docs/walkthrough/render.py`, and not a photograph of a window. The pictures lie in `docs/walkthrough`. They have the colours of a ph pane, without the light that the shader of ph adds, and leave out the first line of each block. Most of them call the demo folder `~`, so your paths are longer. Your hashes, IDs and process numbers differ, and your prompt does too.

### 1. See every worktree on one screen

`q` leaves the screen.

```sh
source docs/walkthrough/demo.zsh
wtt
```

![The screen: eight worktrees in three repositories, with branch, state, age, commits ahead and behind, size, and in amber what is only there](docs/walkthrough/01-screen.svg)
*`wtt`, in a terminal of 110 by 30.*

- **Right:** eight worktrees in three repositories. The names are there at once, sizes come last. `cart` is `merged`, and `login` is `squashed`: its commits are not in main, but its work is. Amber names what exists only there.
- **Broken:** `login` says `open`, a row stays without its facts, or the terminal is garbled after you leave with `q`.

### 2. Ask for the keys

On the screen, press `?`. Escape closes it. Move with `j` and `k` or the arrows and watch the bar glide.

```sh
source docs/walkthrough/demo.zsh
wtt
```

![A panel over the dimmed list that names each key and what it does](docs/walkthrough/02-keys.svg)
*`?` on the screen, in a terminal of 110 by 30.*

- **Right:** the panel lies over the dimmed list, and the bar takes about 200 ms to its new row without making a key wait.
- **Broken:** a key in the panel does something else than it says, or something still moves when you do nothing.

### 3. Find one by typing

On the screen, type `/pay`.

```sh
source docs/walkthrough/demo.zsh
wtt
```

![The list with only the payment worktree left, and the typed text in the title line](docs/walkthrough/03-filter.svg)
*`/pay` on the screen, in a terminal of 110 by 30.*

- **Right:** one of eight is left, and the strip at the bottom names the files and commits that exist only there.
- **Broken:** the row is missing, or the names at the bottom are not in that worktree.

### 4. Go there

On the screen, type `/pay` and press Enter. The screen ends, your shell stands in that worktree, and git says on which branch.

```sh
source docs/walkthrough/demo.zsh
wtt && git branch --show-current
```

![The shell says that it is on the branch feat/payment](docs/walkthrough/04-enter.svg)
*The shell after `/pay` and Enter, in a terminal of 110 by 30.*

- **Right:** it says `feat/payment`.
- **Broken:** a path is printed and the folder has not changed. Then the function `wtt` is missing in this shell, which the first line of the block sets.

### 5. See what a worktree changed

On the screen, move to `payment` and press `d`. Escape closes the panel.

```sh
source docs/walkthrough/demo.zsh
wtt
```

![A panel with two commits, three files and their changes](docs/walkthrough/05-diff.svg)
*`d` on `payment`, in a terminal of 110 by 30.*

- **Right:** two commits and three files: one committed, one edited, one that git does not track yet.
- **Broken:** `notes.md` is missing. It is untracked, and a plain `git diff` would not show it.

### 6. Be stopped from losing work

On the screen, move to `payment`, press `x`, then `y`. Then Escape and `q`.

```sh
source docs/walkthrough/demo.zsh
wtt
```

![A panel that says payment stays where it is, and names the files and the commits in the way](docs/walkthrough/06-refused.svg)
*`x` and `y` on `payment`, in a terminal of 110 by 30.*

- **Right:** nothing is removed. It names the edit, the untracked file, the ignored `.env`, and both commits. The question before `y` names them already.
- **Broken:** the worktree is gone, or one of these is not named. This is the promise of the tool, so it matters more than any other step.

### 7. The same list as text

```sh
source docs/walkthrough/demo.zsh
wtt list --size
```

![The list of worktrees as a table in a frame, with sizes](docs/walkthrough/07-list.svg)
*`wtt list --size`, in a terminal of 110 by 30.*

- **Right:** the same rows as on the screen. `robot-arm` takes 38M, as `du -sh tmp/demo/Programming/work/factory/.github/worktrees/robot-arm` says too.
- **Broken:** it differs from the screen.

### 8. Start new work

```sh
source docs/walkthrough/demo.zsh
wtt new coupons
wtt go coup
git status
```

![wtt new prints the path of the new worktree, wtt go enters it, and git status is clean](docs/walkthrough/08-new.svg)
*The three commands, in a terminal of 110 by 30.*

- **Right:** a new worktree with a branch `coupons` from an up to date main, and you are in it.
- **Broken:** it lies outside of `tmp/demo/Programming/shop/.github/worktrees`, or `git -C tmp/demo/Programming/shop status` shows a new folder.

### 9. Jump by a part of the name

From any repository into any other. The last command matches three on purpose.

```sh
source docs/walkthrough/demo.zsh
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
source docs/walkthrough/demo.zsh
wtt go dark
wtt diff payment
```

![Two commits and three changed files of payment](docs/walkthrough/10-diff.svg)
*The two commands, in a terminal of 110 by 30.*

- **Right:** the same commits and files as in step 5, though you stand in another repository.
- **Broken:** the numbers differ from step 5.

### 11. Never remove one with a program in it

A `sleep` plays the agent here. It starts in `robot-arm`, and you leave it there.

```sh
source docs/walkthrough/demo.zsh
wtt go robot
sleep 600 &
wtt go dark
wtt remove robot-arm --force
kill $!
```

![wtt remove refuses with --force too, because sleep is in the folder](docs/walkthrough/11-busy.svg)
*The five commands, in a terminal of 110 by 30.*

- **Right:** `--force` does not help, and it names `sleep` with its number.
- **Broken:** `robot-arm` is removed while the program runs.

### 12. Remove, look into the trash, and get it back

This prints more than 30 lines, so scroll up for the first ones.

```sh
source docs/walkthrough/demo.zsh
wtt remove payment
wtt remove payment --force
wtt trash
wtt restore payment
wtt go payment
git status --short --ignored
```

![The first removal is refused with four reasons, the second moves the worktree to the trash, and the trash lists it](docs/walkthrough/12-trash.svg)
*The first three commands, in a terminal of 110 by 30.*

![payment is back in its place, with its edit, its untracked file and its ignored file](docs/walkthrough/13-restore.svg)
*The last three commands, in a terminal of 110 by 30.*

- **Right:** the first names four reasons. The second moves it and names again what is only there. The trash holds one. After the restore the edit, the untracked file and the ignored `.env` are all back, and so is the branch.
- **Broken:** the first one removes it, or one of the three lines at the end is missing.

### 13. Clear away what is finished

```sh
source docs/walkthrough/demo.zsh
wtt clean
wtt clean --yes
```

![wtt clean lists two worktrees that can go and one that is kept, and with --yes moves the two to the trash](docs/walkthrough/14-clean.svg)
*The two commands, in a terminal of 110 by 30.*

- **Right:** the first only shows. `cart` and `login` go, and `header` stays because somebody worked in it within the last 24 hours.
- **Broken:** the first one removes something, or an `open` one is on the list.

### 14. Bring main up to date everywhere

```sh
source docs/walkthrough/demo.zsh
wtt update
```

![shop is current, site moved forward by one commit, factory is blocked by an edit in prices.txt](docs/walkthrough/15-update.svg)
*`wtt update`, in a terminal of 110 by 30.*

- **Right:** `site` moves by one commit. `factory` cannot, and it names the file whose edit is in the way. That edit is untouched.
- **Broken:** it says nothing about `factory`, or `tmp/demo/Programming/work/factory/prices.txt` has lost the line `nuts 2`.

### 15. Land a branch

```sh
source docs/walkthrough/demo.zsh
wtt land receipts
git --no-pager log --graph --oneline -5
```

![receipts is merged with a merge commit and moved to the trash, and git log shows the merge](docs/walkthrough/16-land.svg)
*The two commands, in a terminal of 110 by 30.*

- **Right:** a real merge commit on main, the worktree in the trash, and nothing pushed.
- **Broken:** the history is a straight line, or `origin/main` has moved too.

### 16. Feed it to a script

Every command takes `--json`.

```sh
source docs/walkthrough/demo.zsh
wtt list --json | python3 -m json.tool | head -24
```

![The start of the list as JSON, one object for each worktree](docs/walkthrough/17-json.svg)
*The command, in a terminal of 110 by 30.*

- **Right:** plain JSON without a colour code, with `finished`, `busy` and `blockers` for each worktree.
- **Broken:** `json.tool` complains.

### 17. See the look outside of ph, and without it

```sh
source docs/walkthrough/demo.zsh
(unset PH_PANE; wtt list)
NO_COLOR=1 wtt list
```

![The same list twice, first in turning purple, blue and pink, then as plain text without a frame](docs/walkthrough/18-colours.svg)
*The two commands, in a terminal of 110 by 30.*

- **Right:** the first turns through purple, blue and pink, for terminals without the shader of ph. The second has no colour and no frame, as in a pipe.
- **Broken:** the second one still has colour.

The keys `n`, `c`, `u`, `l` and `t` do steps 8 and 12 to 15 from the screen. Each says what it will do and waits for `y`. `l` is only there for a worktree with work to land. Escape closes a panel, and leaves the screen when none is open. When you are done, close the shell and delete the demo:

```sh
rm -rf tmp/demo
```

## Try it on your own things

It has never been run on your real repositories. Begin with what only reads. The first line leaves the demo, if this shell is still in it:

```sh
unset WTT_ROOT; cd /
target/release/wtt list
target/release/wtt clean
```

- **It reads** every repository below `~/Programming` and the one you stand in. It does not look for a repository inside another one, and does not show those without worktrees. Set `WTT_ROOT` to look in one folder only. Expect some seconds with many worktrees.
- **These two write nothing.** `clean` without `--yes` only shows what it would take and what it would keep.
- **Look for a mistake in `clean`:** is a worktree on the list to go whose work you still need? If so, stop there, that is a fault.
- **The first change:** `target/release/wtt remove NAME` on one finished worktree. It moves the folder into the `.git` folder of its repository and deletes the local branch. `target/release/wtt restore NAME` undoes both.
- **Until it is purged** a removed worktree still takes its disk space. After 14 days the next removal in that repository deletes it for good. `target/release/wtt trash --purge --days 0` does so at once, for every repository, and cannot be undone.
- `wtt update` reaches furthest: it fetches from the real remotes of every repository, also of those that `wtt list` does not show, and moves your local main forward. `wtt land` merges into your local main. No command undoes these two. Neither pushes.
- **To have `wtt` in every shell,** add the lines of this block to `~/.zshrc` yourself. Then Enter on the screen changes the folder. Pasted, it holds for one shell:

```sh
export PATH="target/release:$PATH"
eval "$(wtt shell)"
```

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

This runs only the checks whose name or description holds the word (the name of a file does not count). Without `ONLY` it runs all 166, in about 20 minutes:

```sh
make -C worktree-tool test ONLY=remove
```

The checks are in `check`, and those of the separate worker in `holdout`, with `make -C worktree-tool holdout`.

Read `.github/adrs/001-worktree-tool/adrs/ADR-001-what-is-never-lost.md` first: it says what counts as lost work and what stops a removal. After that, `src/facts.rs` decides what is in the way and `src/effects.rs` moves things.
