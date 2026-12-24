# Learnings: phase 1

- 2026-12-24. `git merge-tree` with a temporary object folder still sets the time of an object in the repository when its answer holds that object. No content changes and git has no switch for it. The check that nothing is written compares the content of objects, not their times.
- 2026-12-24. `git diff` writes to the index it reads, also with `--no-optional-locks`. `wtt diff` gives it a copy in a temporary folder. `git status` does not write.
- 2026-12-24. An index of its own with `git add --intent-to-add` makes untracked files show up in `git diff` with numbers and a patch, one call for all of them.
- 2026-12-24. `lsof` beside running git processes is a race. A git that ends while it looks has no parent in the answer, so it cannot be told from a program of somebody else. `lsof` runs before the first git. The screen of phase 4 must keep that in mind.
- 2026-12-24. `GIT_NO_LAZY_FETCH` matters: without it merge-tree on a partial clone asks the remote and gives another answer. The first check for it did not notice, because the fetched objects went to the temporary folder.
- 2026-12-24. A folder that git may not open gives exit 0 and only a warning in `git status`. Its files would be missing from the answer without a word, so the kind `unknown` blocks and the counts are null.
- 2026-12-24. git ends the name of an ignored folder with a slash, but not that of a link to one. That alone tells a cache from a link.
- 2026-12-24. In a fixture two commits with the same text, parent, message and second are the same commit. That made an unmerged branch look merged, until the messages differed.
- 2026-12-24. `lsof` escapes a backslash, a tab, a newline and control characters in names, but prints accents as the file system has them. A path must be escaped the same way before it is compared.
- 2026-12-24. The commits of a submodule that was taken down with `git submodule deinit` stay in the git folder of the worktree. ADR-001 names only submodules that are set up, so nothing tells about them before a purge. Not run, from the git documentation.
- 2026-12-24. Work that reached a branch only by cherry-pick has no reflog entry that starts with `commit`, so once merged it counts as `new` and not as `merged`. That is a miss on the safe side.
- 2026-12-24. The zsh function reads the answer of `wtt go` through a pipe, so stdout is never a terminal there, but the list of matches still goes to one. The look asks each stream by itself.
