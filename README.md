<h1 align="center"><img src="docs/banner.png" alt="phorest: many git worktrees at once" width="820"></h1>

Every git worktree of every repository, from one program. `phorest` lists them, says which are finished or blocked, makes, enters and lands them, and clears away the finished ones. Nothing that exists only in a worktree goes away without being named first, and what goes away can be brought back for 14 days.

![A film of the screen of phorest: eight worktrees in three repositories, the changes of one, a removal that is refused because of work that is nowhere else, and a merged worktree that goes to the trash and comes back.](docs/film.svg)

It is for somebody who runs many agents, each in a worktree of its own, and loses sight of which are finished.

## What you need

- A Mac. Linux is not tried.
- git and make, from Apple's command line tools (`xcode-select --install`). It was tested with git 2.54.0. zsh, lsof and du come with the Mac.
- [Rust](https://rustup.rs) 1.90 or later. It was tested with 1.95.
- For the checks only, [uv](https://docs.astral.sh/uv/): `make setup` uses it to install what they read the screen with.

## Try it

```sh
git clone https://github.com/axsaucedo/phorest.git
cd phorest
make build
```

The first build fetches the crates and takes a minute or two. Then make a small world of three throwaway repositories with eight worktrees in `tmp/demo`, and point this zsh at it:

```sh
sh docs/walkthrough/demo.sh
source docs/walkthrough/demo.zsh
phorest            # the screen: ? shows the keys, q leaves
phorest list       # the same as text
phorest clean      # what is finished and could go. It removes nothing without --yes
```

This shell now stands in the demo and sees only the demo. For your own worktrees, go on in a new shell in the clone, where the program is `./target/release/phorest` until you install it.

[WALKTHROUGH.md](WALKTHROUGH.md) goes through every feature in 17 steps on that demo, with pictures of the real program.

## Install

```sh
cargo install phorest --locked
```

That puts `phorest` into `~/.cargo/bin`. In a clone, `cargo install --path . --locked` does the same. For `phorest go` and Enter on the screen to change the folder, add this to your `.zshrc`:

```sh
eval "$(phorest shell)"
```

It looks for repositories in `~/Programming`, or in the folders that `PHOREST_ROOT` names, separated by colons, and in the repository you stand in. If your code lies elsewhere, set `PHOREST_ROOT` first, or the list is nearly empty and does not say why. `phorest list` and `phorest clean` only read, so begin with those. They run git in every repository they find, and git follows the settings in its `.git` folder, which can name programs. So keep a `.git` folder that somebody else made, as from an unpacked archive, out of these folders.

## What works

![A film of the commands: the list, phorest clean and what it keeps, a restore, a removal that is refused, and a landing with its merge commit.](docs/film-commands.svg)

| Command | Does |
|---|---|
| `phorest` | the screen: one list, with keys for everything below |
| `phorest list [--all] [--size]` | every worktree of every repository, with branch, state, age of its last commit, commits ahead and behind, and what exists only there |
| `phorest new NAME [--repo PATH]` | a worktree and a branch from an up to date main, in `.github/worktrees/NAME` of the repository you stand in, or of PATH |
| `phorest go PART` | jumps to the one whose name holds PART |
| `phorest diff WORKTREE [--patch]` | what it changed since it left main, untracked files included |
| `phorest remove WORKTREE [--force]` | moves it to the trash and deletes its branch |
| `phorest clean [--yes]` | the finished ones that nothing is in the way of |
| `phorest land WORKTREE` | merges it into main with a merge commit and removes it |
| `phorest trash`, `phorest restore ID` | what can be restored, and putting one back as it was |
| `phorest update` | fast-forwards main to origin in every repository |

- Finished means merged, or squashed into main: its commits are not in main, but its work is. The other states: `open` has work that main lacks, `new` has no commit of its own yet, `main` is the main branch, `detached` is on no branch, and `unknown` has no main to compare with.
- WORKTREE is its name, its branch, REPOSITORY/NAME or its path, written in full.
- Every command takes `--json`. In a pipe or with `NO_COLOR` the output is plain.
- It shows which program or agent stands in a worktree, as `lsof` sees it.
- It keeps no state of its own: no database, no settings file, no daemon. The trash is git's own worktrees, moved into the `.git` folder and locked, so whoever deletes a repository deletes its trash too.

## What it does with your work

- `remove`, `clean` and `land` stop when something would be lost or a program is in the worktree, and name it: edits, untracked and ignored files, commits that are nowhere else, a rebase in progress. `remove --force` goes on past what the trash can keep, never past a program that runs.
- A removed worktree moves to the trash with its edits, ignored files and branch. `phorest restore ID` puts it back as it was. After 14 days the next removal in that repository deletes it for good, or `phorest trash --purge` does, which leaves younger ones and does not say so. Until then it still takes its disk space. `phorest trash --purge --days 0` deletes all of the trash now, for good, in every repository. The trash lies in the git folder of its repository: delete that, or clone it anew in its place, and what was in the trash is gone. The 14 days go by the clock of your machine.
- `clean` keeps a finished worktree whose HEAD moved in the last 24 hours, since an agent that works there by absolute path cannot be seen.
- `land` makes the merge commit that git would make, and knows of a conflict before it touches anything. Nothing is ever pushed.
- Ctrl-C during a landing leaves nothing half done. Before main moves, everything is as it was. While git writes the files of main it is let finish, then `land` stops, names the commit and leaves the worktree, and a second `phorest land` ends it.
- Ignored folders named `target`, `node_modules`, `.venv` or `__pycache__` count as caches. They do not stop a removal and are not named, but they go to the trash with the rest. Only a git repository inside one is named. Do not keep work in one.

[adrs/safety.md](adrs/safety.md) has the whole rule, and its known limits.

## What is missing on purpose

- Staging, rebase, conflict resolution, a commit graph and push. It is not a git client.
- Force on the screen. A refusal there names what is in the way, and `phorest remove --force` is typed by hand.
- A settings file. There are two variables, `PHOREST_ROOT`, the folder to look in, and `PHOREST_JOBS`, how much it does at once.
- In a repository in git's reftable format `remove` and `land` are refused, since a restore there would not be exact. `phorest new` works there, and `git worktree remove` clears it away.
- The hooks `pre-merge-commit` and `commit-msg` do not run when a branch lands. It says so if the repository has one.
- The screen does not refresh by itself. It reads the list again after each action.

**Take care:** few people have used it yet. It is not tried with real network remotes, on Linux, with git-lfs or with real commit signing. Agent states beside a worktree show only in a pane of ph (phactory), a terminal multiplexer for agents, and the checks use a stand-in for it. `phorest update`, `phorest new` and `phorest land` change your local main, and no command undoes that.

## How it is checked

The checks are Python programs that drive the built `phorest` from outside, on throwaway repositories under `tmp/`, and each says where its answer comes from.

On 28 December 2026, on a machine that did other work too:

- `make lint` passes, from a fresh clone.
- `make test` has 176 checks, and from a fresh clone all of them passed. Two needed a second run. `screen_motion` times the 200 ms in which the selection moves: it fails at low priority and passes alone. In `commit_blockers` a test repository could lack a commit when the machine was quick, which is mended.
- Of the 176, 123 compare with git, du, lsof or zsh run at that moment, 10 with a published text, 1 with recorded output, and 42 hold only our own rule.
- `make holdout` runs 283 more checks, written apart from the code from what the tool promises. All of them passed.

```sh
make lint                 # formatting, clippy and FORBIDDEN.md
make test                 # the checks in check/
make test ONLY=remove     # only those whose name or sentence holds the word
make holdout              # the checks in holdout/
```

[adrs/](adrs/README.md) is the architecture as it is now, and [.github/adrs/001-worktree-tool/](.github/adrs/001-worktree-tool/) is the design record of version 1, with the research and the spikes behind each decision.

## License

[Apache-2.0](LICENSE). [NOTICE](NOTICE) says what comes from others.
