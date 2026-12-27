# Forbidden dependencies

What this project may not borrow, so nobody can import the hard part instead of building it. `make lint` fails if one appears in `Cargo.lock`.

- **Git libraries:** `git2`, `libgit2-sys`, `gix` and every `gix-*`, `gitoxide`. The tool runs the installed git, so that the tool and the reference cannot disagree about what a repository is.
- **Worktree tools:** `worktrunk`, `git-branchless-lib` and any other. Deciding what is finished and what may be removed is the project.
- **Trash crates:** `trash`. Keeping and restoring a worktree is the project.
- **Process crates:** `sysinfo`, `libproc`. `lsof` is the reference, run live.

Allowed: `serde`, `serde_json`, `crossterm`, `libc`, and what they pull in. Anything else needs its reason in the commit or the pull request that adds it.
