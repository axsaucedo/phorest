# Research learnings: git facts

- 2026-12-24: No single git command lists everything that exists only in a worktree. It takes status, `ls-files -v` and `rev-list`, and an edit hidden by a clean filter is still not seen. The trash is the real protection.
- 2026-12-24: A linked worktree inside an ignored folder of another worktree is deleted by `git worktree remove` with no message. The owner's `.github/worktrees/` layout makes this possible.
- 2026-12-24: A `GIT_CEILING_DIRECTORIES` entry does not count when git starts in that very folder, so the scripts also list the parent folder. From the git documentation, not tested here.
- 2026-12-24: The first version of some cases was too weak: the filter edit was not staged, and the weak stat edit fell in the same second as the last status. Both gave a wrong picture of git until fixed.
- 2026-12-24: `git merge-tree --write-tree` equal to main's tree is not enough. After a merge that main reverted, git takes the branch itself as the merge base and sees nothing to add. Asking again with `--merge-base` set to the branch's start shows the revert.
- 2026-12-24: The strict rule misses a merge commit when main changed the same lines later. The owner lands with merge commits, so we expect this often, and the ADR must say what the list shows for it.
- 2026-12-24: A merge driver in the settings can make merge-tree say that unmerged work is in main.
- 2026-12-24: `git branch -d` deletes a branch that is in no main when it is in its own upstream.
- 2026-12-24: merge-tree with `GIT_OBJECT_DIRECTORY` in a temporary folder writes nothing into the repository, so the plan's reason to keep it off real repositories in spike 6 no longer holds.
- 2026-12-24: When a worktree inside the main checkout is replaced by a plain folder, `git status` there answers for the main checkout with exit 0. `rev-parse --absolute-git-dir` tells the difference.
- 2026-12-24: `git worktree list` shows no `prunable` line for a missing worktree that is locked, nor for one replaced by another repository.
- 2026-12-24: git on macOS changes a split accent into the composed one, so paths from git and from the file system can differ as text.
- 2026-12-24: `origin/HEAD` stays stale after the remote changes its main branch. fetch does not update it.
