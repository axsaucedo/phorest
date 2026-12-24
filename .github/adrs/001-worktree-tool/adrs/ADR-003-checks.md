# ADR-003: how we know it works

Status: approved.

Checks are Python programs that drive the built `wtt` from outside. They share no code with `src/`. The standard library is enough, plus `pyte`, a terminal emulator, for the screen.

- `check/` holds the builder's checks, `holdout/` those of a separate worker who writes from the intents and the ADRs and never sees `src/`. A builder never opens `holdout/`. When a holdout fails, the orchestrator passes on the intent that broke and what was seen, not the check.
- Every check runs on throwaway repositories under `./tmp`, with its own `HOME`, `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_NOSYSTEM` and `GIT_CEILING_DIRECTORIES`, and an environment built from nothing, so `ph` is never reached. Two jobs at most.
- Every check says where its answer comes from: `live` (git, du or lsof run at that moment), `recorded`, `published`, or `rule` (our own words). `make test` prints the count of each.
- **Facts** are compared with git asked in a different way than the tool asks it: parents counted from `git log`, trees compared by content, not the same command read twice.
- **Effects** run on twins: `wtt` in one repository, plain git commands in the other, then refs, trees, index, files and worktree lists are compared.
- **Nothing lost** is a generated check. It builds worktrees with random mixes of what ADR-001 lists, runs random commands, and hashes everything before and after. Every file and commit must be in place, named in a refusal, or back after a restore. The seed is printed.
- The screen is driven through a pseudo terminal and read from `pyte`. The exact colours of the look are compared with phactory's numbers, a published specification of its own.
- **The real event is in the first set of checks of a phase,** not only generated cases: a real removal with a real program in the folder, a real kill, a real push by somebody else, a real terminal.
- **The holdouts for a phase are written before its builder starts,** and the open questions of their writer go back into the ADRs first.

`make test` runs `check/`, `make holdout` runs `holdout/`, `make lint` runs `cargo fmt --check`, `clippy` and the forbidden list, `make count` counts commits to the product, its checks and the records.
