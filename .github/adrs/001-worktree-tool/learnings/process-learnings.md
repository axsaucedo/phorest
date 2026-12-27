# Learnings: the process

- 2026-12-24. The review of the ADRs by a separate worker found two ways to lose work that the author had not seen. It ran the doubtful cases on throwaway repositories instead of arguing.
- 2026-12-24. A `cd` in the orchestrator's shell carried it into a worker's worktree. Paths are full since then.
- 2026-12-24. With eleven runs on ten cores the load is over 200. Times measured here are only good for comparing with each other.
- 2026-12-25. All checks and holdouts passed, and a fresh worker who was told to make the tool lose work still found twelve ways in half an hour. Checks written from a design share its blind spots. The attack belongs after each phase, not once at the end.
- 2026-12-25. A full gate takes about 40 minutes, longer than some of the work it judges. Fixtures that are made once and copied would have paid for themselves by phase 2.
- 2026-12-25. The limit on the size of a commit came late. Nine feature commits are over 150 lines of product code, the largest 758.
- 2026-12-25. A worker who had not written the walkthrough followed it from a fresh clone. All 18 steps went as written, because the pictures and the commands come from one real shell session. What was wrong stood in the sentences around them: that `shell` takes no `--json`, that all pictures shorten the path, and how far the search for repositories reaches. A script can hold commands to the truth, claims need a reader.
- 2026-12-25. `make test ONLY=review` finds nothing, since the word is compared with names and descriptions and not with files.
- 2026-12-25. The first walkthrough was tried by typing it into one shell from top to bottom, and the owner still could not use it: he pastes single blocks into whatever shell is open. Each block is now pasted into a fresh shell in `/`. That found what typing never showed: a comment is an argument in a plain zsh, a program sent to the background may not be there yet for the next line, and a demo that is made anew deletes the folder its shell stands in.
- 2026-12-27. Ctrl-C is not a kill of our program. The checks killed `wtt` at every git call, and all was well, because git lived on. At a terminal the signal goes to the whole group, so git died and `wtt` lived, which left main half written, or a worktree on no branch. A check for Ctrl-C has to type it into a real terminal or signal the group.
