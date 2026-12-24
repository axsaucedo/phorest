# Spike 7: landing and updating

## Hypothesis

`git merge` and a fast-forward overwrite an ignored file that the incoming commits track, and `--no-overwrite-ignore` stops both. A conflict can be undone exactly. Running the command again after a crash is safe.

## Run it

```
python3 .github/adrs/001-worktree-tool/research/spikes/07-landing.py          # everything, about 2.5 minutes under load
python3 .github/adrs/001-worktree-tool/research/spikes/07-landing.py hooks    # one question
```

git 2.54.0 (Apple Git-157), macOS with a filesystem that ignores case. All repositories are throwaway ones under `./tmp`. The tables below are the real output, shortened. "Our land" is the sequence at the end of this note.

## Results

**An ignored file on disk, and a commit that tracks the same path.**

| command | plain | with `--no-overwrite-ignore` |
|---|---|---|
| `merge --no-ff` | exit 0, **overwritten** | exit 0, **overwritten**: the option has no effect |
| `merge --no-ff -s resolve` | not run | exit 0, **overwritten** |
| `merge --ff-only` | exit 0, **overwritten** | exit 1, kept |
| `checkout --detach` | exit 0, **overwritten** | exit 1, kept |
| `pull --ff-only`, `reset --keep`, `read-tree -m -u` | exit 0, **overwritten** | not run |

**The same in other shapes.** No message from git in any of the lost cases.

| ignored on disk | incoming | `merge --no-ff --no-overwrite-ignore` | `merge --ff-only --no-overwrite-ignore` | our land |
|---|---|---|---|---|
| `data.local` | `data.local` | lost | exit 1, kept | stop, kept |
| `logs/run.txt` | a file `logs` | lost, the whole folder | exit 1, kept | stop, kept |
| a file `logs` | `logs/run.txt` | lost | exit 1, kept | stop, kept |
| `DATA.LOCAL` | `data.local` | lost | exit 1, kept | stop, kept |
| `logs/run.txt` | `logs/other.txt` | exit 0, kept | exit 0, kept | merged, kept |

A check of our own also works: list the paths the merge result adds, and look whether anything is there. It found all four. It is not needed with the sequence below, and it leaves a gap between looking and merging.

**Other work in the main checkout.** The branch changes `a.txt` and adds `new.txt`.

| main has | `merge --no-ff` | `merge --ff-only` | our land |
|---|---|---|---|
| untracked `new.txt` | exit 2, kept | exit 1, kept | stop, kept |
| `a.txt` edited or staged | exit 2, kept | exit 1, kept | stop, kept |
| `b.txt` edited | merged, kept | merged, kept | merged, kept |
| `b.txt` staged | exit 2, kept | merged, still staged | merged, still staged |
| `a.txt` edited, `merge.autoStash=true` | **exit 0**, `a.txt` in conflict, the edit in a stash | the same | stop, kept |

After every refusal, files, index and refs hash the same as before. `--no-ff` leaves one internal file, `AUTO_MERGE`, in the git folder in some of them.

**Main behind, ahead, diverged, no remote, unreachable.**

| main is checked out | `git fetch origin main:main` | our update |
|---|---|---|
| in the main checkout or a linked worktree | exit 128 in every state, it refuses a branch that is checked out | behind: fast-forwarded, tree clean. ahead: nothing to do. diverged: stop. |
| nowhere | behind: exit 0. ahead or diverged: exit 1, main not moved | the same answers as above |
| in a folder that was deleted | exit 128 | stop, main's folder is missing |

No remote and an unreachable remote give exit 128 from git at once. A remote that hangs has no limit of git's own, so our update stops it after a time limit and says so. `git update-ref` on a checked out main moves it without a word and leaves the incoming file showing as a staged deletion.

**A conflict.** Hashes of files, index and refs, before and after `git merge --abort`.

| main has | after the abort |
|---|---|
| nothing else, or an edited or untracked file elsewhere | identical |
| an ignored `data.local` that the branch tracks | **differs: `data.local` is lost**, although nothing was merged |
| our land (asks `git merge-tree` first) | identical, no merge was ever started |

**The process dies.**

| when | left behind | run again |
|---|---|---|
| after the merge, before the removal | merged, worktree and branch there | "Already up to date", no second merge commit; our land finishes the removal |
| after the removal, before the branch goes | branch only | our land deletes the branch |
| `merge --no-ff` killed in its hook, before its commit | files and index changed, no `MERGE_HEAD` | plain merge refuses, `merge --abort` says there is no merge |
| killed while writing files, plain or ours | `index.lock` and some new files; HEAD and main unmoved | refuses because of the lock. With the lock gone it refuses because of the new files. |

**The branch.**

| branch | plain git | our land |
|---|---|---|
| behind main | merged | merged |
| no commits of its own | "Already up to date", exit 0, then removed | stop |
| worktree has edited or untracked files | merges, then the removal refuses | stop before the merge |
| worktree has an ignored file | merges, removes, **file lost** | stop before the merge |
| merged, its upstream is behind | `branch -d` refuses | uses its own check |
| main checked out nowhere | cannot merge | merged, two parents |

**Hooks and signing.**

| command | what runs | a failing hook |
|---|---|---|
| `merge --no-ff` | pre-merge-commit, commit-msg, post-merge | pre-merge-commit: exit 1 and a merge left in progress; the abort gives an identical state |
| `merge --no-ff --no-verify` | post-merge | - |
| `merge --ff-only`, and our land | post-merge only | post-merge: ignored, exit 0 |
| `worktree add` | post-checkout | exit 1, but the worktree and branch are made |

With `commit.gpgSign=true`, `merge --no-ff` signs. `commit-tree` does **not** sign unless it gets `-S`.

**New.** The exclude line works when the exclude file is empty, has no newline at its end or does not exist, is written once, and is not written when `.gitignore` covers the folder. Without it main's status shows `?? .github/`. A name with a slash works. An existing branch, and `fix` when `fix/z` exists, are refused by git with exit 255.

## Verdict

Half right. Git overwrites ignored files in silence in both merges. `--no-overwrite-ignore` stops it for a fast-forward and does nothing for `--no-ff`. A conflict can be undone, except for an ignored file that was already overwritten. Running again is safe after a crash between the steps, not after a crash while git writes files: there nothing is lost, but a person has to clear the lock.

## What it means for the tool

Never run `git merge --no-ff`. Make the merge commit first without touching a checkout, then fast-forward main to it. The history is the same, and the fast-forward is the merge where the protection works. It also cannot leave a merge in progress, and it works when main is checked out nowhere.

### update main

1. `git remote get-url origin`. If it fails: no remote, use local main and say so.
2. `git fetch origin` with a time limit, killing the whole process group. If it fails: say so and go on with the last known `origin/main`.
3. `git rev-list --left-right --count refs/heads/main...refs/remotes/origin/main`. Both above zero: diverged, stop. Not behind: done.
4. Find where main is checked out with `git worktree list --porcelain -z`.
   - Somewhere: `git -C <there> merge --ff-only --no-overwrite-ignore --no-autostash refs/remotes/origin/main`. If the folder is missing, stop.
   - Nowhere: `git fetch . refs/remotes/origin/main:refs/heads/main`.

### land

1. Update main. Diverged: stop.
2. The worktree must be clean: `git status --porcelain --untracked-files=normal --ignored` is empty, apart from known caches. Remember the branch's commit as `TIP` and main's as `OLD`.
3. `git merge-base --is-ancestor TIP refs/heads/main`. If it is, and `TIP` is in `git rev-list --first-parent refs/heads/main`, stop: no commits of its own. If it is and is not in that list, it has landed already: go to step 7.
4. `git merge-tree --write-tree refs/heads/main TIP`. Exit 1: conflict, stop. Nothing was touched. Otherwise the first line is `TREE`.
5. `git commit-tree TREE -p OLD -p TIP -m "Merge branch 'NAME'"`, with `-S` when `git config --type=bool commit.gpgSign` says true. The result is `C`.
6. Main checked out somewhere: `git -C <there> merge --ff-only --no-overwrite-ignore --no-autostash C`. Nowhere: `git update-ref refs/heads/main C OLD`. Any failure: stop, main has not moved.
7. Remove the worktree the way ADR-001 says (the script uses `git worktree remove`).
8. `git update-ref -d refs/heads/NAME TIP`, which refuses if the branch moved meanwhile.

### new

1. Update main. Diverged: stop.
2. `git check-ignore -q .github/worktrees/NAME/x`. The path inside the folder matters, because a pattern that ends in a slash does not match a folder that does not exist yet. If it is not ignored, add `/.github/worktrees/` to the file named by `git rev-parse --path-format=absolute --git-path info/exclude`, creating the folder, and adding a newline first when the last line has none.
3. `git worktree add --no-track -b NAME .github/worktrees/NAME refs/heads/main`, run in the main checkout. If it fails, look whether the worktree is there: a failing post-checkout hook gives exit 1 after everything is made.

### Limits of this

- Our land skips pre-merge-commit and commit-msg. The tool should say so when a repository has one of them. That is a choice for an ADR.
- A branch that landed by a plain fast-forward looks like a branch with no commits of its own. Our land stops, which is the safe side.
- A left over `index.lock` is reported, never deleted: another git may be running.
- The script's land does not call update first, does not pass `-S` and does not look for skipped hooks. Each part was run alone. The refusal of `update-ref` when a branch moved meanwhile is read in git's manual, not run.
- Not run: submodules, sparse checkouts, LFS filters, real ssh remotes and password prompts, Linux, a power cut.
