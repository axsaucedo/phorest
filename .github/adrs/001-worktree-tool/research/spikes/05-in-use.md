# Spike 5: in use

**Hypothesis.** `lsof` can say who uses a worktree, fast enough to ask before every removal, and we can tell "nobody" from "it failed".

**Run.** `python3 05-in-use.py`, about 30 seconds. It starts its own processes, waits until each says it is ready, and stops them.

## Who is seen

One call lists everything, `lsof -nP -w -F pcLfn`, and we keep the paths that equal the folder or start with the folder and a slash.

| Process | Seen as |
| --- | --- |
| Shell whose folder is inside | `cwd` |
| Shell that entered through a link | `cwd`, with the real path |
| Open file, own folder outside | the file |
| Shell script inside, own folder outside | the script |
| Shell in the sibling folder `w2` | not seen, as it should be |
| Program that opens, writes and closes by absolute path | **not seen**, 0 of 10 looks |
| Processes of other users | **not seen**, 0 of 208. Asking for pid 1 gives exit 1 and no message |
| My own processes alive during the whole call | 743 of 743 |

After the folder is renamed, `lsof` shows the same processes under the new path.

## Paths

- `lsof` prints real paths. A path through a link matches nothing. `/tmp` is `/private/tmp`. Resolve the folder first.
- A newline in a name is printed as a backslash and an `n`. In the C locale `é` is printed as `\xc3\xa9`. In a UTF-8 locale it is printed as it is.

## Exit codes

| Call | Exit | Output | Message |
| --- | --- | --- | --- |
| `+D`, folder in use | 1 | yes | none |
| `+D`, nobody there | 1 | none | none |
| `+D`, no such folder | 1 | none | a warning |
| `+D`, no such folder, with `-w` | 1 | none | the usage text |
| Bad option | 1 | none | yes |
| Everything | 0 | about 50,000 lines | none |

With `+D` the exit code says nothing: it is 1 in every case we tried, also when it finds something. The full list gives 0, and always holds the process that asked.

## Time

Seconds, three runs, load 263 on 10 cores.

| Call | Times |
| --- | --- |
| Everything | 0.41, 0.50, 0.47 |
| Only my processes, `-u` | 0.61, 0.35, 0.44 |
| Only folders, `-d cwd` | 0.32, 0.28, 0.27 |
| `+D`, a folder of 3 files | 0.25, 0.26, 0.30 |
| `+D`, a folder of 20,000 files | 2.11, 1.97, 1.71 |

## What ph adds

`ph ls --json` took 0.12 seconds. It is a list with one object per pane: `pane`, `parent`, `tab`, `tab_name`, `folder`, `program`, `kind`, `session`, `state`, `message`, `shell`, `focused`, `temporary`, `zoomed`. The states seen were `working`, `idle`, `done` and `none`. So ph adds a name and a state for the pane, which `lsof` cannot. It has no process id, so a pane can only be matched by its folder.

None of the 19 panes had a folder with `/worktrees/` in it, though this worker was working in such a worktree at that moment. An agent that sits in the main checkout and works by absolute path is invisible to both.

**Verdict.** Holds for my own processes that sit in the folder or hold a file open. It cannot see an agent that works by absolute path, nor other users.

An earlier run missed two processes because it looked after a fixed two seconds. After waiting for each to say ready, both are seen.

## What it means for the tool

- Make one full `lsof` call and filter it ourselves. One call serves all worktrees. Never use `+D`.
- Run it with `LC_ALL=en_US.UTF-8`, on the resolved path.
- Treat the answer as good only if the exit code is 0 and our own process is in the list. Anything else means "unknown", and unknown refuses.
- Look again after the rename into the trash. Someone who came in between is still visible there, and the worktree can be put back.
- Say "no program seen", not "not in use". Only the trash protects against an agent that works by absolute path. A recent change time in the folder would be a useful extra warning. We did not test that.
- The user's own shell may sit in the worktree being removed. It is seen too, so the tool must decide what to do with it.
