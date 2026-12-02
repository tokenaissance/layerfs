# v2 → v3: one row per reviewer finding

v2 was reviewed and found unsound in four places.  v3 changes exactly those
four; it does not re-derive the rest of v2.  `plan`/`tree` profiles, I4's
retirement, case 10's "real, not deterministically schedulable" label and the
trace printing are unchanged.  No `hide_path` session key is added to the model
or the plan, and no `hide_path` key is claimed to be required.

| # | Severity | v2 defect | v3 fix | Evidence |
|---|---|---|---|---|
| 1 | HIGH | `finalize` set `done` from A's sweep alone (never from M).  Trace 37 ended at `DEADLOCK:abort:S` with M at `settle` (op 21 staged) and reported I2 for that **call-return transient**: the refused call looked finished while its concurrent marker still held the deletes. | `model.finalize` now requires every caller that *started* (A, B, M, S) to have committed or aborted; the REL release is still required when the call has a pre-registered intent.  37 and 40 report **no I2** (only the 40P01 event), and M's `settle`/`M:commit` delete rows 20 and 21.  README's "loses the adoption" is retracted; the `hide_path` key is re-derived as **not needed by any obligation** (39/40 kept as sensitivity). | `37_*__RECOVERS.md`, `40_*__RECOVERS.md` (new trace class: abort → completed state); the `__DEADLOCK` traces show `done=False` at the abort |
| 2 | HIGH | The `delete_stack` `Option` slot was not modelled: `Config.slot_mode` was declared and never read, case 24 differed only by `sweep_gate`, and `scan_rows` ignored `project = $2`, so the shipped unnamed intent (`project = NULL`) and the slot's `params![stack, Some(record.name), op]` were indistinguishable. | `slot_mode` is read (`sweep_pair_named`); `scan_rows` models the pair's `$2` (named / NULL); a Branch-scope row whose `branch` row is gone (`scope="branch-detached"`) is the one row only `project = $2` matches.  Case 24 is the `slot=None` re-derivation and shows the narrowed `ALL_PROJECT` scan (`S:lock:1` only: op 23 dropped); 41 (slot pair) adopts op 23, 42 (re-derived, PG) shows the vacuity, 43 (re-derived, SQLite) is caught by I2(c). | `24_*__COMPLETES.md`, `41_*__HOLDS.md`, `42_*__HOLDS.md`, `43_*__I2.md` |
| 3 | MEDIUM | `A:prescan-pass` was dead: every PostgreSQL removal fixture seeded a live row, so the pre-scan always refused (28/33 vacuous). | A new `branch_remove_prescan` scenario has dead rows only and a marker write that refuses (`A:marker-refuse`: `RETIRE_INSERT` returns 0 → `Busy`), so the pre-scan passes and a real admission is rolled back.  Reported under **plan** (holds: the sweep adopts) and **tree** (I2: no sweep). | `51_*__HOLDS.md`, `52_*__I2.md` |
| 4 | MEDIUM | Seven mapped actions were unexercised: `B:keep`/`B:refuse` (suppressed by `_b_enabled`'s pre-filter), `B:no-row-refusal` (no B-done fixture), `M:prescan-refuse` (the only non-settleable row, op 19, is `branch-other`, outside M's `all_branch` scan), `REL:none`/`S:gone` benign. | `_b_enabled` gates only B's *start*, so B's own transitions decide; new fixtures: a live project row (53), a same-ms `gc_mark_uncertain` row (54), a `done` row for B's own op (55), a live Branch-scope row for M (56), an unlocked sweep with a concurrent successful settler (57), a caller whose own intent is already `done` (58).  `--audit-labels` now reports **zero** unexercised mappings (71 emitted). | `53`–`58` traces; `python3 check.py --all --audit-labels` |

## State space and matrix

`python3 check.py --all`: **59/59** cases match their expectation, **2 142**
reachable states in total (largest single configuration: 219), in under one
second.  No cap is used to justify termination.

## Verdicts that changed against v2

| Case | v2 | v3 | Why |
|---|---|---|---|
| 37 | 40P01 + **I2** | 40P01, **no I2** | `done` waits for M; M's `settle`/`commit` delete 20/21 |
| 40 | 40P01 + **I2** | 40P01, **no I2** | same; the shared key still does not serialise |
| 39 | "the fix" | sensitivity only | the key removes the event, not a violated obligation |
| 10/11/12/13 | 72/98/72/72 states | 163/219/163/163 | `_b_enabled` no longer pre-filters a live row, so B can start before RL releases the holder (verdicts unchanged) |
| 23/24 | fixture without a `$2`-only row | fixture carries op 23 | the narrowed scan is now visible |
| new | — | 41, 42, 43, 51–58 | slot/`$2`, pre-scan pass, the seven actions |
