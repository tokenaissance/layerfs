# v4 → v5: one row per reviewer finding

v4 was reviewed against the round-22 question and found wrong in two places:
the detached-Branch lemma's conclusion is false on PostgreSQL (the row is
writer-reachable), and I9 was described as the sweep's protection although it
is a pair-provenance rule and the early-return gate existed only for
`delete_stack`.  v5 applies **option A** for the first and the **`admit_ran`**
gate for the second; the rest of v4's transition system is carried over.

| # | Severity | v4 defect | v5 fix | Evidence |
|---|---|---|---|---|
| 1 | HIGH | The lemma said no writer-reachable store contains a Branch-scope intent whose `branch` row is gone.  False: `branch.remove` reads the Branch (`branch_remove.rs:29`), then registers (`:37`), and a concurrent `project.delete` can commit `layer_stack_retired` between them (it releases its project key at `:621-637`); the filtered `branch/by_name.sql` then makes `gc_remove_branch` return `Missing(Branch)`, and a crash before release leaves the intent.  PostgreSQL compaction deletes the `branch` row (`compact/cleanup.rs:511-512`) but only compaction-kind intent rows (`:738-740`), so the Branch-scope row survives; after compaction frees the LayerStack name (`stack/name_taken.sql` joins only `layer_stack`), a same-name new project's refused `delete_stack` reaches it only through `project = $2`. | **Choose (A): validate every Branch-scope intent in `register_in`.**  Generalize `validate_mount` into `validate_scope`: `Store` unchanged, `Project` unchanged (validating `project.delete`'s own retry would break `Retired`/`Absent`), `Branch` requires the filtered `branch::branch` lookup and `layerstack::layer_stack(record.stack)`; refuse `Missing(Branch)`/`Missing(LayerStack)` before `settle_dead`.  The registration holds the project key shared (Branch key exclusive) and `project.delete` takes the project key exclusively for registration and marker, so the race cannot register.  A crashed intent is settled/refused by `project.delete`'s own `all_project` registration before the marker; only compaction removes Branch rows and its Store-exclusive key excludes a live intent.  **No shipped caller breaks**: `branch.remove` is the only production Branch-scope `gc_register` caller and has just read the Branch; Init/merge/project.delete/store.compact are Project/Store scope.  Tests that build Branch-scope intents directly need a live Branch fixture. | Model **I10**: 59 (refusal, no row, no sweep) and 60 (validation mutant inserts the detached row).  §6.2.6 rewritten; §6.3 item 11 gets `11/branch_register_refused_sqlite`/`_pg` and the `11/name_reuse_detached_pg` crash/compaction/name-reuse fixture.  The old synthetic op-23 pair fixtures remain the pair-rule witness. |
| 2 | MED | I9 is a pair-provenance rule, but v4 said "must not run when the early `Retired`/`Absent` return left the slot `None`" as if that were the sweep's protection.  It covers `delete_stack` only: `remove_path`'s pre-admit `Missing(LayerStack)` (`removal.rs:157-158`) and `remove_branch`'s `Missing(Branch)` (`:79`) have no slot, so "sweep on any `Err`" runs without an admission pair; a retry that reappears after the slot was filled is kept by the `FOR UPDATE` scan + tuple, not by I9. | Add an **`admit_ran` flag** to every removal wrapper (`remove_branch`, `delete_stack`, `remove_path`), set only after the pre-admission reads pass and the pair is known; gate the sweep on it.  The `delete_stack` slot is the pair store, not the gate.  Gate the registration sweep the same way on a `validate_scope` refusal (the missing mechanism for §6.2 item 3's "do not sweep a validate_mount failure").  State the **lock/tuple** (plus the own-intent keys where held) as the sweep's protection; **keep I9 as the pair rule**. | Model **I5** (gate) and **I9** (pair): 23 holds, 24 I5+I9, 61/63 hold, 62/64 I5+I9; 65/67 hold and 66 I1 show the retry protection is the lock+tuple.  §6.2 item 2/3, §6.2.6 and §6.3 item 11 updated. |

## Matrix and totals

`python3 check.py --all`: **68/68** cases match, **2 378** reachable
states, **3 330** transitions, largest single configuration **199** states,
maximum depth 19.  `--all --audit-labels`: **78** emitted actions, no phantom
anchor and no unexercised mapping.  No cap is used to justify termination.

## Cases added

| Case | Obligation | What it pins |
|---|---|---|
| 59 `branch_register_retired_plan` | — | fix A refuses the Branch-scope registration before the scan; no row, no sweep |
| 60 `branch_register_retired_mutant` | I10 | the same call without `validate_scope` inserts the detached row |
| 61 `branch_remove_missing_plan` | — | pre-admission `Missing(Branch)`; `admit_ran` false; no sweep; own intent released |
| 62 `branch_remove_missing_mutant` | I5, I9 | "sweep on any `Err`" runs with no admission pair |
| 63 `hide_path_missing_plan` | — | pre-admission `Missing(LayerStack)`; no sweep |
| 64 `hide_path_missing_mutant` | I5, I9 | the same mutant for `remove_path` |
| 65 `branch_remove_retry_kept` | — | a retry reappearing after the scan is re-read live and kept |
| 66 `branch_remove_retry_opid_mutant` | I1 | `op_id`-only applier deletes the live retry |
| 67 `branch_remove_retry_tuple_nolock` | — | the tuple alone keeps the new-owner retry; 66 is the `op_id` mutant |

## Obligations and what remains unverified

I5 now reads "the sweep runs only after the admission ran (`admit_ran`)" and
I9 stays "the scan is that admission's pair".  I10 is new: a Branch-scope
intent is registered only with a live Branch and stack.  I4 stays retired;
I1/I2/I3/I6/I7/I8 are unchanged.

**Remaining obligations.**  The detached-row invariant is now a code-shape
obligation (I10), not a model axiom, but `gc_intent` still has no FK to
`branch`, so it is enforced by `register_in` and the key ordering rather than
by the schema.  §6.3 item 11's store fixtures are the real-store witness and
must be run (the `_pg` halves are NOT_RUN without
`LAYERFS_TEST_POSTGRES_URL`; a NOT_RUN is unmet, never a pass).  The
`hide_path` key remains a policy deferral under §8 item 3; the model does not
add one.  The 40P01 I2 deferral (37/40) is unchanged and accepted.

## Dossier text applied

The exact §6.2 item 2/3, §6.2.6, §6.3 item 11 and `## 形式模型` text is applied
in [`814-analysis.md`](../814-analysis.md), and the model/README/mapping are
regenerated from the same change.
