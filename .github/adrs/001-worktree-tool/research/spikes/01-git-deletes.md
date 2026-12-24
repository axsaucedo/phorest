# Spike 1: what git deletes in silence

**Hypothesis.** `git worktree remove` deletes ignored files and hidden edits without a word, and one git command can list them first.

**Rerun.** `python3 .github/adrs/001-worktree-tool/research/spikes/01-git-deletes.py`. One to three minutes on the loaded machine, one git process at a time, git 2.54.0 (Apple Git-157), macOS.

## Cases

"-" means nothing was listed. In listing A, `!` is ignored, `?` is untracked, `1`, `2` and `u` are tracked. The --force column is only tried when the plain command refuses.

| Case | git worktree remove | What is lost | with --force | A: status | flags: ls-files -v | C: status on a fresh index | D: own commits |
|---|---|---|---|---|---|---|---|
| clean | **removed** | nothing to lose | - | - | - | - | 0 |
| modified | refused | - | removed, file gone | 1 .M a.txt | - | 1 .M a.txt | 0 |
| staged | refused | - | removed, file gone | 1 A. n.txt | - | ? n.txt | 0 |
| staged then file put back | refused | - | removed, file gone | 1 MM a.txt | - | - | 0 |
| untracked | refused | - | removed, file gone | ? u.txt | - | ? u.txt | 0 |
| untracked with showUntrackedFiles no | **removed** | file gone | - | ? u.txt | - | ? u.txt | 0 |
| ignored file | **removed** | file gone | - | ! .env | - | ! .env | 0 |
| ignored folder | **removed** | file gone | - | ! logs/ | - | ! logs/ | 0 |
| ignored by info exclude | **removed** | file gone | - | ! notes.md | - | ! notes.md | 0 |
| tracked edit inside ignored folder | refused | - | removed, file gone | 1 .M logs/kept.log | - | 1 .M logs/kept.log | 0 |
| skip worktree edit | **removed** | file gone | - | - | S a.txt | 1 .M a.txt | 0 |
| assume unchanged edit | **removed** | file gone | - | - | h a.txt | 1 .M a.txt | 0 |
| sparse checkout clean | **removed** | nothing to lose | - | - | S other/y.txt | 1 .D other/y.txt | 0 |
| sparse checkout edit outside | refused | - | removed, file gone | 1 .M other/y.txt | - | 1 .M other/y.txt | 0 |
| mode change with fileMode false | **removed** | file gone | - | 1 .M a.txt | - | 1 .M a.txt | 0 |
| same size and time with weak stat | **removed** | file gone | - | 1 .M a.txt | - | 1 .M a.txt | 0 |
| edit hidden by a clean filter | **removed** | file gone | - | - | - | - | 0 |
| empty folder | **removed** | file gone | - | - | - | - | 0 |
| stash | **removed** | commit kept | - | - | - | - | 0 |
| branch commits | **removed** | commit kept until the branch is deleted | - | - | - | - | 0 |
| detached commits | **removed** | commit unreachable, a gc deletes it | - | - | - | - | 1 |
| commit reset away | **removed** | commit kept until the branch is deleted | - | - | - | - | 0 |
| own ref refs worktree | **removed** | commit unreachable, a gc deletes it | - | - | - | - | 1 |
| rebase stopped and clean | **removed** | commit unreachable, a gc deletes it | - | - | - | - | 1 |
| rebase with conflict | refused | - | removed, file gone | u UU a.txt | - | 1 .M a.txt | 0 |
| submodule clean | refused | - | removed, nothing to lose | - | - | - | 0 |
| submodule commit with ignore all | refused | - | removed, commit gone | 1 .M sub | - | 1 .M sub | 0 |
| nested repo | refused | - | removed, file gone | ? nest/ | - | ? nest/ | 0 |
| nested repo in ignored folder | **removed** | file gone | - | ! logs/ | - | ! logs/ | 0 |
| nested worktree | refused | - | removed, file gone | ? in/ | - | ? in/ | 0 |
| nested worktree in ignored folder | **removed** | file gone | - | ! logs/ | - | ! logs/ | 0 |
| locked | refused | - | refused | - | - | - | 0 |
| locked with ignored file | refused | - | refused | ! .env | - | ! .env | 0 |

- **A** is `git status` with every user setting that can hide a file overridden.
- **C** is the same status against a new index made with `GIT_INDEX_FILE=<temp> git read-tree HEAD`.
- **D** counts commits that only this worktree's private refs hold.

## Cost

5,000 tracked files and 20,000 ignored files in 200 folders, median of 5, load 252.6. The load was very high, so compare the numbers with each other and do not take them as absolute.

- git status --porcelain: 37 ms
- A, --ignored=matching: 39 ms
- A, --ignored=traditional: 77 ms
- ls-files -v: 29 ms
- C, fresh index: 491 ms
- entries with matching: 1 with traditional: 20000

## Verdict

**The first half holds.** git is not a safe reference for removal. With exit 0 and no message it deletes ignored files and folders, a repository or a linked worktree inside an ignored folder, untracked files when `status.showUntrackedFiles=no`, edits under `skip-worktree` and `assume-unchanged`, a mode change when `core.fileMode=false`, an edit with the same size and time under weak stat settings, and edits that a clean filter hides. It also drops the only refs to commits made on a detached HEAD, in a stopped rebase or under `refs/worktree`.

**The second half does not hold.** No single command sees everything. The best single one is A:

```sh
git --no-optional-locks -c core.fsmonitor=false -c core.fileMode=true -c core.trustctime=true -c core.checkStat=default status --porcelain=v2 -z --untracked-files=all --ignored=matching --ignore-submodules=none
```

It costs about the same as a plain `git status`. `--ignored=matching` names an ignored folder once; `traditional` names every file in it and is slower. A misses edits under the two index flags and commits. Two more commands cover those:

```sh
git ls-files -v -z
git rev-list HEAD --glob=refs/worktree --glob=refs/bisect --not --branches --tags --remotes
```

In the first, a lower case letter is `assume-unchanged` and `S` is `skip-worktree`. A flagged file that exists on disk counts as a possible edit. In a sparse checkout the `S` files are absent, and that is fine. git drops the flag by itself when such a file comes back.

C names the hidden edits exactly, but it hashes every file, costs more than ten times as much, and misses content that is only in the index. It is not worth it as the default.

**Seen by none of them:** edits hidden by a clean filter, and empty folders. A nested repository or a folder is one entry, so what is inside it is not described.

## What it means for the tool

- Never call `git worktree remove` as the safety check. Run A, `ls-files -v` and `rev-list` first, and refuse on anything that is not a known cache.
- The filter case shows that a list can never be complete. Moving the whole folder to the trash is the real protection, and the list is what the user is told.
- An ignored folder must be checked for a linked worktree inside it. The owner's own layout, `.github/worktrees/` in an ignored folder, makes that possible. `git worktree list` gives the paths to compare.
- The branch reflog goes with the branch. A commit that was reset away survives the removal of the worktree, but not the deletion of the branch.
- Submodules: plain git refuses, even when clean. With `--force` a commit made inside the submodule is gone.
- A locked worktree is refused, also with one `--force`.

## Not run

fsmonitor and the untracked cache giving a stale answer, and Git LFS.
