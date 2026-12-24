# Learnings: holdouts

- 2026-12-24. A stand-in program that behaves as the ADRs say, kept in `./tmp`, found more faults in the checks than reading them did. Six checks were wrong at first, and each looked like a fault of the product.
- 2026-12-24. `git rev-list --exclude=refs/heads/NAME --branches` excludes nothing and says nothing. With `--branches` the pattern must be `NAME`.
- 2026-12-24. git sets a new time on an object it finds again, also through `GIT_ALTERNATE_OBJECT_DIRECTORIES`. A repository that is only read can show a changed time in its git folder with the same content.
- 2026-12-24. macOS takes a pseudo terminal away once the first program of its session ends, so its settings cannot be read afterwards. A shell that starts the program can note them.
- 2026-12-24. The kernel sets the flag PENDIN by itself when a program goes back from raw mode. Comparing terminal settings as text needs to leave it out.
- 2026-12-24. After a removal the branch's reflog is gone, so a restored branch has lost the proof that it was finished. The ADRs do not say what the list shows for it.
- 2026-12-24. One check takes 3 to 10 seconds at a load of 130, so the whole set takes a quarter of an hour and more. Most of it is git starting.
