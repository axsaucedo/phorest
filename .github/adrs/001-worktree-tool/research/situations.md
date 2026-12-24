# Situations for our checks

At most 40 situations that matter to the 14 intents, collected on 2026-12-24 and written in our own words. The numbers in the headings are the intents of the portfolio page. Each line names where the idea comes from. The answer it gives is the behaviour we want, so it is our own rule until a check compares it with a live program.

Sources: lazygit (MIT), `pkg/integration/tests/worktree`, setups and descriptions read on a shallow clone. git (GPL-2.0), `t/t2400` to `t2407`, only the names of the scripts and the titles of their tests. worktrunk.dev, the pages switch, list, merge and remove, read through a page reader. No code is copied and none of it was run.

## List and facts (1, 13)

1. A bare repository whose only checkouts are linked worktrees. The list shows them, and the bare entry is not a worktree. (lazygit bare_repo.go; git t2402)
2. A repository whose git folder and files live in different places, through `core.worktree` or a bare dotfiles repository. (lazygit separate_work_tree_config.go, dotfile_bare_repo.go)
3. The command starts in a symlink that points into a subfolder of a repository. It finds the right repository and reports real paths. (lazygit symlink_into_repo_subdir.go)
4. A worktree in the middle of a rebase or a bisect has a detached HEAD, but still belongs to its branch. (lazygit associate_branch_rebase.go, associate_branch_bisect.go; git t2400)
5. A detached worktree has no branch name. It is listed by its short commit and reached by its path. (lazygit add_from_branch_detached.go; worktrunk.dev/list, /remove)
6. A worktree whose folder is gone is shown as missing and does not break the rest of the list. (git t2402, t2400)
7. A locked worktree whose reason has a newline or a quote in it. The output still parses. (git t2402)
8. The main worktree is broken. The linked ones are still listed. (git t2402)
9. Worktrees that link to their repository by relative paths are listed with absolute ones. (git t2402)
10. A worktree that lives inside the main checkout is one worktree, not untracked files of main. (lazygit worktree_inside_repo.go)
11. A value that could not be found out is different from a value that is empty, in the JSON. (worktrunk.dev/list)

## Finished or not (2, 12)

12. A branch was squash merged and main has moved on since. It counts as finished. (worktrunk.dev/remove)
13. A branch was squash merged with a conflict solved by hand. The simulated merge does not prove it, so it is not called finished without other proof. (worktrunk.dev/remove)
14. A branch points at the same commit as main and its worktree has edits. The branch has nothing of its own, the worktree does. (worktrunk.dev/list)
15. Local main lags behind origin/main and the branch is merged only there. The answer names which main it used. (worktrunk.dev/remove, /switch)

## Create and enter (3, 4)

16. The branch exists already and has no worktree. The user is told, or gets a worktree on it, never a reset branch. (lazygit add_for_existing_branch.go; git t2400)
17. The branch is checked out in another worktree. A second checkout is refused and the existing path is given. (lazygit new_worktree_picker.go; git t2400)
18. The branch exists only on the remote. The new local branch starts there. (lazygit add_from_remote_branch.go; worktrunk.dev/switch)
19. The target folder exists and is empty, or exists and holds files. The second is refused and nothing in it changes. (git t2400; worktrunk.dev/switch)
20. The target path is still registered to a worktree whose folder was deleted by hand, with and without a lock. (git t2400)
21. The name has spaces, slashes or characters a folder should not have. (lazygit location_candidates.go; git t2400)
22. A repository with no commits yet. There is no main to start from. (git t2400)
23. A post-checkout hook runs, and fails, while the worktree is made. (git t2400)
24. The command starts in a linked worktree or in a subfolder. The new worktree still goes to the folder of the main checkout. (git t2400)
25. The exclude line is written once, from any worktree, into the one exclude file they share. (lazygit exclude_file_in_worktree.go)
26. A branch name and a folder name are the same text. The branch wins, and the answer says which one was entered. (worktrunk.dev/switch)

## Remove, clean up, in use (5, 6, 8)

27. Remove the worktree and its branch when the branch has commits that are nowhere else, and only some of them are pushed. (lazygit remove_worktree_and_delete_local_and_remote_branch.go)
28. Remove a worktree with a new, an edited or a staged file. It is refused and the files are named. (lazygit force_remove_worktree.go; git t2403)
29. Remove a worktree with a submodule that has been set up. git refuses even when it is clean. (lazygit force_remove_worktree_with_submodules.go; git t2403)
30. Remove the main checkout, or the worktree the command runs in. (git t2403; worktrunk.dev/switch)
31. Remove a locked worktree, or clean up all with one locked among them. It is left alone and named. (git t2403; worktrunk.dev/merge)
32. Clean up registrations of missing worktrees, but not of a locked one that may be on a disk that is not plugged in. (git t2401, t2403)
33. A branch moves between the check and its deletion. The branch stays. (worktrunk.dev/remove)
34. A program with its folder in the worktree is still running. One that changed folder or uses absolute paths is not seen that way. (worktrunk.dev/remove)

## Update and land (9, 10)

35. Main is behind and checked out in another worktree. That folder moves with it, and the current folder does not change. (lazygit fast_forward_worktree_branch.go, fast_forward_worktree_branch_should_not_pollute_current_worktree.go)
36. Main is held by a rebase or a bisect in some worktree. Updating it is refused. (git t2407)
37. Land from another worktree than the one that lands. Only the landed one is removed. (worktrunk.dev/merge)
38. Landing works but its removal is refused. The answer says that the merge is done and what is left. (worktrunk.dev/merge)

## Get back (11)

39. A worktree folder was moved or renamed by hand. After a repair, its branch, index and edits are as before. (git t2403, t2406)
40. The place to restore to is taken, by files or by another worktree. Restore is refused and overwrites nothing. (git t2403)

## Not covered by these sources

Disk use (7) and the screen (14) have no useful situation there. Ignored files are not named in any of git's test titles for removal, and Worktrunk's backup leaves them out. Those checks have to come from our own rule and from the spikes.
