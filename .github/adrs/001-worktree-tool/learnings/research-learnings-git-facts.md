# Research learnings: git facts

- 2026-12-24: No single git command lists everything that exists only in a worktree. It takes status, `ls-files -v` and `rev-list`, and an edit hidden by a clean filter is still not seen. The trash is the real protection.
- 2026-12-24: A linked worktree inside an ignored folder of another worktree is deleted by `git worktree remove` with no message. The owner's `.github/worktrees/` layout makes this possible.
- 2026-12-24: A `GIT_CEILING_DIRECTORIES` entry does not count when git starts in that very folder, so the scripts also list the parent folder. From the git documentation, not tested here.
- 2026-12-24: The first version of some cases was too weak: the filter edit was not staged, and the weak stat edit fell in the same second as the last status. Both gave a wrong picture of git until fixed.
