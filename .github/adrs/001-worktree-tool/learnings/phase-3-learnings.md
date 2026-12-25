# Learnings: phase 3

- 2026-12-24. `git merge --ff-only` writes the files before it locks the branch. With a `main.lock` left behind it fails, main has not moved, and the new files are there as staged changes. `git update-ref --stdin` with `prepare` and `abort` tries the lock first and changes nothing.
- 2026-12-24. `git worktree add -b` that fails in a filter takes its folder away, but leaves the branch and the empty folders above it. `wtt new` makes the branch by itself first, so it knows that the branch is its own to delete.
- 2026-12-24. On a disk that ignores case, `git branch Main` beside a packed `main` works and lists both, although their loose files would be the same one. `wtt new` refuses a name that differs only in case.
- 2026-12-24. A remote that is set up as a mirror fetches over the local branches by force. `wtt update` calls it `blocked` and does not fetch. The force is from the git documentation, not run.
- 2026-12-24. A fetch in a session of its own is not reached by Ctrl-C, so a hanging one would outlive `wtt`. A signal is noted and the fetch is stopped from inside.
- 2026-12-24. `git fetch . COMMIT:refs/heads/main` keeps main also with `fetch.prune` set and with protocol version 0. Both were doubted and run.
- 2026-12-24. A refusal that git gives only at `git branch` comes after main has moved. `fix` beside `fix/z` and a file in the place of a folder had to be asked before.
- 2026-12-24. The error that `main.rs` prints for `--json` goes through a map that sorts its fields. `update` prints its own document to keep the order of ADR-002.
- 2026-12-24. `git merge-tree` reads `.gitattributes` from the folder it starts in. With another branch checked out there, a `merge=union` line of main is missed and it reports a conflict that `git merge` on main does not have. `GIT_ATTR_SOURCE` set to the commit of main gives the right answer.
- 2026-12-24. With the same dates and signer, the commit of `merge-tree` and `commit-tree` has the same hash as that of `git merge --no-ff`. Comparing one hash compares tree, parents, author, message and signature.
- 2026-12-24. A landing that first brings main up to date and then merges moves main twice, and a conflict or a file in the way would leave it half way. The merge commit is made on top of what origin has, so main moves once or not at all.
- 2026-12-24. A branch whose commits all came by cherry-pick is `new` once main has it, since its reflog has no entry that starts with `commit`. A cut off landing knows it by the merge commit in main.
- 2026-12-24. Where main is checked out has to be read right before main moves. A `git switch` in between made the fast-forward land on the other branch. `wtt update` reads it right before too, but a gap of a few git calls stays in both.
- 2026-12-24. `git hook list NAME` says which hooks git would run, those from the settings too, and leaves out a file that is not executable. It was run with git 2.54 only. If a git does not know it, no hook is named.
- 2026-12-24. If git itself dies while it writes the files of main's checkout, `index.lock` and some new files stay. Spike 7 ran this. A second landing refuses until a person clears them. If only `wtt` dies, git ends its work and the second run goes on.
- 2026-12-25. The .git file of a worktree in the trash names its git folder by an absolute path. After a move of the repository it leads nowhere, and after cp -R it leads into the original, so any git started there changes the wrong repository.
- 2026-12-25. An entry in a reflog is a weak hold: `gc.reflogExpire=now` lets a plain `git gc` empty it. git gc also does not count what only MERGE_HEAD or MERGE_AUTOSTASH names. Ordinary refs hold.
- 2026-12-25. lsof shows the socket of git's fsmonitor daemon by a relative name, `fsmonitor--daemon.ipc`, when the path is too long for a socket.
