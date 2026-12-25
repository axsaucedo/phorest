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

Each picture is a rendering of the program's real output, typed into a real zsh by `docs/walkthrough/render.py`, and not a photograph of a window. It has the colours of a ph pane, without the light that the shader of ph adds. The pictures call the demo folder `~`, so your paths are longer. Your hashes, IDs and process numbers differ, and your prompt does too.
