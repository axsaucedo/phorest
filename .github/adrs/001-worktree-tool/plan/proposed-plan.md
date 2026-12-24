# Proposed plan

Status: approved 2026-12-24 by the orchestrator, after a separate worker reviewed it.

Four phases, each one worker in one worktree, each ending in something that works. A second worker writes the holdouts from the intents and the ADRs, and never sees `src/`. It started beside phase 1. No later phase starts before its holdouts are merged and the questions they raised are answered in the ADRs. The first checks of a phase hold the real event, not only generated cases. Two workers at most, two jobs at most.

A phase starts with its checks, which fail, and ends when they pass. Phase 2 starts only when the holdouts for ADR-001 are merged and seen to fail. At each gate the orchestrator reads the report and the diff, rewrites `STATUS.md`, runs `make lint`, `make test` and the holdouts for the finished commands on the merged result, and only then starts the next phase.

| Phase | What works at the end | Intents | How it is verified |
|---|---|---|---|
| 1. Facts | `list`, `go`, `diff`, `shell`, with JSON, sizes and who is in it; `make setup`, `build`, `run`, `test`, `lint`, `count` | 1, 2, 4, 7, 8 (seeing), 12, 13, the look of text | git asked another way, `du`, `lsof`; the histories of spike 2; one case per kind of blocker in ADR-001; nothing is written to a repository that is only listed |
| 2. Remove and get back | `remove`, `clean`, `trash`, `restore`, the purge | 5, 6, 8 (never removing), 11, 13 | twins, hashes before and after, a kill after each step, the generated "nothing lost" check |
| 3. Main | `new`, `update`, `land` | 3, 9, 10, 13 | twins against plain git, local bare remotes, a remote that hangs, a conflict, ignored files in main's checkout |
| 4. The screen | `wtt` without a command | 14, the look | keys through a pseudo terminal, read with `pyte`; one check per intent 1 to 12 done from the screen, the effects checked by git |

**At gate 1** the orchestrator times `wtt list --json` on generated repositories of the shape and number that spike 6 counted on the owner's. `RUN.md` forbids running the tool on his real ones, so the first real list is his.

**Close.** All checks and holdouts again, a review of the whole for what can be cut, and `REPORT.md`.

**Steer triggers.** A holdout about lost work fails: the phase stops until the cause is known. A generated check loses a file: the same. A list of the real repositories takes over 20 seconds: look at the calls before the screen is built. The source passes 3,500 lines before phase 4: stop and cut.

**Code.** `src/main.rs` for the commands and output, `src/git.rs` for calls to git, `src/facts.rs`, `src/effects.rs`, `src/screen.rs`. Fewer if they fit. `check/` is one shared helper and one file per phase.
