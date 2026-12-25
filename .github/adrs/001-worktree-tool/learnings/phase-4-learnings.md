# Learnings: phase 4

- 2026-12-25. The screen gets in its own way: its git and du stand in the worktrees, and `lsof` names them as what makes one busy. A gate lets readers run together, and the look for programs and every change alone. A change also stops the reading.
- 2026-12-25. A question can be open before the facts of its worktree are known, and then named no blockers. It is built again when the facts arrive. A removal was never at risk, since `wtt remove` looks by itself.
- 2026-12-25. On a loaded laptop more than 200 ms can pass between two drawings. Motion that asks only the clock whether it is over then never draws its end. It is over when the end was drawn.
- 2026-12-25. crossterm: `poll(0)` never reads, so waiting keys need a wait of 100 us. After half an escape sequence its next read waits for a key. VMIN 0 and VTIME 0 end that. Escape and a letter in one read arrive as Alt and the letter.
- 2026-12-25. macOS sets PENDIN by itself when a terminal goes back to whole lines. A check that compares `stty -g` has to leave that bit out.
- 2026-12-25. A killed program on macOS does not end until somebody has read what it wrote to its terminal. A harness that waits for its end has to read meanwhile.
- 2026-12-25. When the leader of a session ends, its terminal is taken away, and nobody can ask for its settings any more. The checks run the program from a small shell that asks before and after.
- 2026-12-25. A picture finds what no check does: cut words, two keys that glow alike in a question, a doubled "with". A check finds what no picture does: the end of a motion that is missing once in many runs.
- 2026-12-25. A screen in motion is read too early. Each wait in the checks is for the state after it, and a step is counted only once the bar rests.
