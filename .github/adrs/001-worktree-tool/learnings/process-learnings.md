# Learnings: the process

- 2026-12-24. The review of the ADRs by a separate worker found two ways to lose work that the author had not seen. It ran the doubtful cases on throwaway repositories instead of arguing.
- 2026-12-24. A `cd` in the orchestrator's shell carried it into a worker's worktree. Paths are full since then.
- 2026-12-24. With eleven runs on ten cores the load is over 200. Times measured here are only good for comparing with each other.
