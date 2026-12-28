# Spike 6: speed

**Hypothesis.** Parallel git calls list many repositories and worktrees fast enough for a screen.

**Run.** `python3 06-speed.py` for generated repositories. `python3 06-speed.py FOLDER` also reads the repositories in that folder. Every call has optional locks, fsmonitor, lazy fetch and the lfs filter switched off, and git's settings point at a throwaway folder.

The machine was under heavy load, so all times are pessimistic. Only one pass over a real folder was made.

## Generated: 40 repositories, 38 linked worktrees, 300 files each

| Call | Items | 1 thread, s | 2 threads, s |
| --- | --- | --- | --- |
| `git worktree list --porcelain -z` | 40 | 1.03 | 0.59 |
| `git for-each-ref` for the name of main, then again with `ahead-behind` | 40 | 2.07 | 1.22 |
| Both kinds of status, one after the other | 78 | 8.67 | 4.34 |

## More threads

An earlier run, made before the limit of two jobs, used about four times as many generated repositories and linked worktrees. It used other calls: `rev-list` per worktree for the counts, and plain status.

| Threads | 1 | 4 | 8 | 10 | 16 | 32 |
| --- | --- | --- | --- | --- | --- | --- |
| Seconds, everything | 65.3 | 13.9 | 6.7 | 5.6 | 5.2 | 5.5 |

The gain ends at about the number of cores. The order was 1, 4, 8, 16, 32, 10 and the load moved, so read it as a shape. That version of the script is not kept.

## A folder with many repositories, only read

Walking it for repositories took 0.15 s, then 0.04 s.

| Call, 2 threads | ms per item |
| --- | --- |
| `git worktree list`, per repository | 14 |
| `git for-each-ref` twice, per repository | 37 |
| Both kinds of status, per worktree | 55 |

| Status, one call | Median, s | Slowest, s |
| --- | --- | --- |
| plain | 0.041 | 1.03 |
| `--untracked-files=all --ignored=matching` | 0.045 | 0.49 |

The two took turns to go first, so the disk cache favours neither. Over all worktrees the full status costs about 3% more.

**Verdict.** Holds in part. Listing is fast enough if the screen fills in as answers arrive. It is not instant.

## What it means for the tool

- Find repositories by walking on every start. It is cheap, and no index is needed. Stop at a folder that holds `.git`, and skip links and the known heavy folders. A repository inside a repository is then not found.
- Skip a repository whose `.git/worktrees` is missing or empty: that needs no git call.
- Per repository: one `worktree list`, and `for-each-ref` for main and for all ahead and behind counts. Per worktree: one full status. Use the full status always, since it is the one that shows ignored files.
- **Estimate** for linked worktrees only, from the times above, 2 threads: some seconds under this load. With as many threads as cores it should be a few times less. That was not measured.
- Use as many threads as there are cores, not more. Show names at once and fill in the states.
