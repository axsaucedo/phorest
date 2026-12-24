# Spike 6: speed

**Hypothesis.** Parallel git calls list about 170 repositories and 160 worktrees fast enough for a screen.

**Run.** `python3 06-speed.py` for generated repositories. `python3 06-speed.py ~/Programming` also reads the real ones. Every call has optional locks, fsmonitor, lazy fetch and the lfs filter switched off, and git's settings point at a throwaway folder.

The machine was at load 195 to 260 on 10 cores, so all times are pessimistic. Only one real pass was made.

## Generated: 40 repositories, 38 linked worktrees, 300 files each

| Call | Items | 1 thread, s | 2 threads, s |
| --- | --- | --- | --- |
| `git worktree list --porcelain -z` | 40 | 1.03 | 0.59 |
| `git for-each-ref` for the name of main, then again with `ahead-behind` | 40 | 2.07 | 1.22 |
| Both kinds of status, one after the other | 78 | 8.67 | 4.34 |

**Estimate for 170 repositories,** times 4.25, 2 threads, one kind of status: 2.5 + 5.2 + 9.2, about 17 seconds.

## More threads

An earlier run, made before the limit of two jobs, used 170 generated repositories with 160 linked worktrees. It used other calls: `rev-list` per worktree for the counts, and plain status.

| Threads | 1 | 4 | 8 | 10 | 16 | 32 |
| --- | --- | --- | --- | --- | --- | --- |
| Seconds, everything | 65.3 | 13.9 | 6.7 | 5.6 | 5.2 | 5.5 |

The gain ends at about the number of cores. The order was 1, 4, 8, 16, 32, 10 and the load moved, so read it as a shape. That version of the script is not kept.

## Real, totals only

| | |
| --- | --- |
| Walk for repositories | 0.15 s, then 0.04 s, 579 folders read |
| Repositories | 151, 32 of them with linked worktrees |
| Depth below the top folder | 53 at 1, 95 at 2, 22 at 3, 119 at 5. This counts places where `.git` is a file too |
| Places where `.git` is a file | 138: linked worktrees outside their repository, or submodules |
| Worktrees | 318 with the main ones, 167 linked |
| Not clean / with ignored files | 73 / 257 |

| Call, 2 threads | Items | Seconds | ms per item |
| --- | --- | --- | --- |
| `git worktree list`, every repository | 151 | 2.17 | 14 |
| `git worktree list`, only those with linked ones | 32 | 0.47 | 15 |
| `git for-each-ref` twice, every repository | 151 | 5.58 | 37 |
| Both kinds of status | 318 | 17.59 | 55 |

| Status, one call | Sum, s | Median, s | Slowest, s | Failed | Output, KB |
| --- | --- | --- | --- | --- | --- |
| plain | 17.3 | 0.041 | 1.03 | 0 | 67 |
| `--untracked-files=all --ignored=matching` | 17.8 | 0.045 | 0.49 | 0 | 305 |

The two took turns to go first, so the disk cache favours neither. The full status costs about 3% more.

The owner's global ignore file was not read, because the settings were pointed elsewhere. So "not clean" may be too high. One repository gave no count. We did not look at why.

**Verdict.** Holds in part. Listing is fast enough if the screen fills in as answers arrive. It is not instant.

## What it means for the tool

- Find repositories by walking on every start. It is cheap, and no index is needed. Stop at a folder that holds `.git`, and skip links and the known heavy folders. A repository inside a repository is then not found.
- Skip a repository whose `.git/worktrees` is missing or empty: that needs no git call, and left 32 of 151.
- Per repository: one `worktree list`, and `for-each-ref` for main and for all ahead and behind counts. Per worktree: one full status. Use the full status always, since it is the one that shows ignored files.
- **Estimate** for linked worktrees only, from the times above, 2 threads: 0.5 + 1.2 + 4.7, about 6 to 7 seconds under this load. With as many threads as cores it should be a few times less. That was not measured on the real ones.
- Use as many threads as there are cores, not more. Show names at once and fill in the states.
