# Learnings: the close

- 2026-12-25. Taking out what was written twice made `src/` easier to read, but hardly shorter. A shared function costs its own lines, and most copies were three to eight lines long. The size comes from behaviours, so a smaller program needs a decision to drop one.
- 2026-12-25. The screen took the JSON of its own commands apart by field name and drew the rows again. With `Deserialize` on the types that write the JSON, both draw with the same functions. That would have been the cheaper start.
- 2026-12-25. A check can cause a real panic without a hook in the product: the screen starts its own file again, and the check puts another program in that place.
- 2026-12-25. `screen_motion` asks that a move takes more than 0.15 s. The curve is within half a cell of its end after about 150 ms, so on a quiet laptop the check can fail by less than a millisecond. It did once in about ten runs.
