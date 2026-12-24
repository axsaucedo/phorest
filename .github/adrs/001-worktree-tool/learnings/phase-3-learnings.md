# Learnings: phase 3

- 2026-12-24. `git merge --ff-only` writes the files before it locks the branch. With a `main.lock` left behind it fails, main has not moved, and the new files are there as staged changes. `git update-ref --stdin` with `prepare` and `abort` tries the lock first and changes nothing.
- 2026-12-24. `git worktree add -b` that fails in a filter takes its folder away, but leaves the branch and the empty folders above it. `wtt new` makes the branch by itself first, so it knows that the branch is its own to delete.
- 2026-12-24. On a disk that ignores case, `git branch Main` beside a packed `main` works and lists both, although their loose files would be the same one. `wtt new` refuses a name that differs only in case.
- 2026-12-24. A remote that is set up as a mirror fetches over the local branches by force. `wtt update` calls it `blocked` and does not fetch. The force is from the git documentation, not run.
- 2026-12-24. A fetch in a session of its own is not reached by Ctrl-C, so a hanging one would outlive `wtt`. A signal is noted and the fetch is stopped from inside.
- 2026-12-24. `git fetch . COMMIT:refs/heads/main` keeps main also with `fetch.prune` set and with protocol version 0. Both were doubted and run.
- 2026-12-24. A refusal that git gives only at `git branch` comes after main has moved. `fix` beside `fix/z` and a file in the place of a folder had to be asked before.
- 2026-12-24. The error that `main.rs` prints for `--json` goes through a map that sorts its fields. `update` prints its own document to keep the order of ADR-002.
