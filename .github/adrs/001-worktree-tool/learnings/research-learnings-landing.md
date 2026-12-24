# Research learnings: landing

- 2026-12-24: `git merge --no-ff --no-overwrite-ignore` accepts the option, exits 0 and still overwrites the ignored file. Only a fast-forward and a checkout honour it.
- 2026-12-24: A merge that ends in a conflict has already overwritten ignored files, and `git merge --abort` does not bring them back.
- 2026-12-24: Making the merge commit with `merge-tree` and `commit-tree` and then fast-forwarding to it closes that hole with git's own check, and needs less code than a check of ours.
- 2026-12-24: `git commit-tree` ignores `commit.gpgSign`. Without `-S` a landing would be unsigned in a repository that signs everything.
- 2026-12-24: With `merge.autoStash=true` a merge exits 0 and leaves the user's file in conflict. Exit 0 does not mean the tree is fine, so `--no-autostash` is always passed.
- 2026-12-24: `git worktree add` exits 1 when a post-checkout hook fails, with the worktree and the branch both made.
- 2026-12-24: A merge killed in its pre-merge-commit hook leaves changed files and index but no `MERGE_HEAD`, so `git merge --abort` cannot help.
- 2026-12-24: At a load average near 200 a local `git push` took more than 30 seconds and broke the first run of the spike. Copying one prepared repository instead of building each made the script finish in 148 seconds.
