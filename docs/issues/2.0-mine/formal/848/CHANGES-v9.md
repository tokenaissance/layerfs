# Plan change: v8 (A, seal table) -> v9 (design D, no new table)

v9 switches the `#848` plan from **A** (the Store-side `gc_sealed_generation`
seal of v5-v8) to **design D** (`design-d.md`): no new table, no kind-4 key,
no PostgreSQL v4 -> v5 chain.  The durable state is the record itself.  The A
model (`archive/a-seal/model.py`/`archive/a-seal/check.py`/`archive/a-seal/seal_choice_*`) and `design-d.md` are kept as the
comparison record; the D model is `design_d_model.py`/`design_d_check.py`
(13/13 seeds closed for D and D-sqlite; `D-skip` 6/13 OPEN, `D-noread`/B 11/13 OPEN; the delete-by-name mutant `D-name` 12/13, OPEN via INV-ORPHAN).

## Removed from the plan (A surface)

- **§6.5's seal contract** and every implementation list: the
  `gc_sealed_generation` table, `gc_seal_generation`, `sealed.rs`, the
  statement-map `put`/`get`, the `insert.sql` `{sealed}` predicate and its
  `$19/$20/$21` binds, the `register_in` seal read, kind 4, the legacy reset
  and the skip-step-3 path.
- **§36 "schema 上线" entirely**: SQLite `add_gc_seal`; PostgreSQL
  `SCHEMA_VERSION` 4 -> 5, `TABLES` 27 -> 28, `POSTGRESQL_LATEST`, `PHASES`,
  `format_of`, `refusal`, `evidence`, `POSTGRES_SCHEMA_4`, `OUTDATED`,
  `upgradable_store`, both `From` impls, the frozen v4/v5 SQL, `columns.txt`,
  `V4_*`/`V5_*`, the 4 -> 5 step and chain, and the upgrade tests.
- **§37's seal-only mutants** (`seal-one-message`, `seal-place-less`,
  `seal-register`, `pg-version-chain`) and the kind-4 lock-order claims; §37
  keeps only the kind-5 contract, now in D.
- **§5.B step 2's** seal sentence; **§6.2(2)'s** seal prerequisite and
  skip-step-3; **§6.4's** seal paragraph/skip condition; **§6.3's** seal
  fixtures.
- `archive/a-seal/model.py`/`archive/a-seal/check.py` are not edited: they remain the A model and are still
  run as the A comparison (`archive/a-seal/check.py --audit` PASS below).

## Added (design D)

- **Kind 5 only**: `hash(catalog, sandbox)`, framing `sandbox` only, no
  machine/generation, taken session-shared by every named registration and
  session-exclusive by the sweep.  The existing name-key text is kept.
- **`reread_in_lock`**: every named registration (placed and place-less,
  `one_message` and `register_separately`) re-reads the record of the side
  that registers, inside the kind-5 shared hold, before the insert.  Absent,
  unreadable, or generation/machine mismatch -> retryable `Busy`.
  `MountPlace` becomes a hint; the bind request/daemon carries the record
  directory.
- **Sweep order**: kind-5 session-exclusive -> **both** records checked (any
  present-but-unreadable -> `left`, never delete; both present -> normal; one
  present + one absent **with** a same-generation tombstone/marker -> continue
  with the present record; both absent -> clear the marker; one absent without
  that evidence -> `left(orphan)` under the key, by the record check itself and
  not by lock contention, keeping the present record and deleting nothing;
  INV-ORPHAN and the `D-name` mutant keep that rule load-bearing) -> fresh
  §7.12 Store read (seen -> leave, no phase) ->
  phase + deletes (worker `Forget` first, then the home record, both inside the
  held key) -> release.
- **No skip path**: `intents-ended` is advisory; every delete re-does the
  record check and the fresh read; a stale phase is reset on recovery.
- **SQLite lock in the Store directory** (not the home `.reconcile` alone) plus
  a shared-lock helper; docker + SQLite falls back to A if the Store directory
  is not shared.
- **PostgreSQL `one_message`**: the key is taken before the pipelined message
  (the message cannot read a file) and released after; or every named mount
  falls back to `register_separately`.  The cost is +1 Store round trip.
- **D fixtures** (§6.3): registration-first, sweep-first late refusal,
  place-less, unreadable, G/G+1, crash-and-reread, SQLite lock, one-message,
  and the two-record crash tails (worker deleted / home deleted / the
  no-marker orphan).
- **README/mapping** updated to v9; **§6.5** carries the D contract, the honest
  assumptions list and the three conditions; **§36** is now the short "why not
  A" note.

## Why not A (the four migration traps)

1. `v5/columns.txt` is not v4: the seal table adds 1 table / 6 columns, so an
   un-recomputed `columns.txt` rolls the upgrade back at `LFU02`.
2. message-2 hard-codes the chain start at 3 and `catalog_incarnation = g+1`;
   the 4 -> 5 chain must derive `columns_v{from}`/`source_v{to}`/`{to}`/`g+1`.
3. the v4 arm of `refuse_pre_2_0` is missing: a v4 Store is reported
   `Current` or `store upgrade` is unreachable without the four-part
   `POSTGRESQL_LATEST`/`format_of`/`refusal`/`evidence` change.
4. the A seal itself has the stale-generation defect D removes: the
   `(machine, sandbox)` row survives a re-create and refuses a generation-less
   mount of the new generation until the next retire.

## Honest assumptions / residual risks

- **PostgreSQL session loss while the sweep keeps deleting**: the session key
  is freed on the server when the connection drops while the process may still
  be deleting; A's transaction-exclusive seal does not have this window and
  the D model does not cover it.
- **The docker worker/home distinction**: the re-read is the worker record and
  the delete must call the worker `Forget` under the held key; if `Forget`
  cannot run under it, D does not close on docker and A is the fallback.
- **SQLite lock visibility**: the lock is in the shared Store directory, not
  the home `.reconcile`; if the directory is not shared by both sides, that
  backend uses A.
- **One record gone, the other present, with no same-generation
  tombstone/marker**: the sweep writes `left` and keeps the orphan (e.g.
  `remove` deleted the home record while the worker record remains); it is the
  one new residual of the two-record rule and needs `remove`/`Forget` or a
  re-create to converge.
- The model covers one registration, one Store, two records (home/worker) and
  the deletes as two steps (worker then home, incl. both crash tails and the
  no-marker orphan); it does not model the `Forget` round trip, the
  multi-Store sweep, `remove`/`reclaim_daemon`, or NFS `flock`.

## The three conditions (`design-d.md` §5)

1. The re-read is of the record of the side that registers, inside the key,
   and the sweep reads **both** records and deletes the present ones inside
   the key (docker: the worker record via `Forget` first, then the home
   record).
2. No skip path: `intents-ended` is advisory; every delete re-does the record
   check and the fresh read; a stale phase is reset on recovery.
3. The SQLite lock is visible to both sides (the shared Store directory); if
   not, use A on that backend.

## Results (v9 re-run)

```text
$ python3 design_d_check.py --variant all --seed all
D          13/13 seeds CLOSED (D-sqlite same 13/13; 166/166/195/45/122/34/23/17/166/139/83/101/23 states)
D-skip     6/13  OPEN  (INV-DEL: crashed_phase/place_less/plain/pre_shared/intent_live/home_deleted_worker_present)
D-noread   11/13 OPEN  (INV-STALE: the insert committed on a side whose record was gone;
                        the two CLOSED are the unreadable seeds, where no delete happens)
D-name     12/13 OPEN  (INV-ORPHAN on worker_deleted_home_present_orphan:
                        scan_begin -> scan_delete_by_name(home); the rule is load-bearing)

$ python3 archive/a-seal/check.py --audit
guard audit: 141720 guarded transitions checked over 11 plan scenarios
  ...
  PASS: no guarded transition was reachable without its guard.
```

The `--audit` output is the A-model audit, unchanged: `archive/a-seal/check.py`/`archive/a-seal/model.py` are
the A comparison and were not edited.  The D model run is the v9 plan check
(D / D-sqlite closed on every seed; `D-skip` and `D-noread` reproduce their
documented violations).

Neither run touches the repository code; both are model checks over the plan
Neither run touches the repository code; both are model checks over the plan
text.  `archive/a-seal/check.py --audit` still passes because the A model is kept unchanged.

## Round 30 (review F1/F2)

- **F1 (high), the phase gate is gone from §5.B.**  The marker-lifetime line
  no longer chooses between steps 3-5 and 4-5 by `phase`: `Equal` now means
  "always redo steps 3-5; `phase` is advisory and selects nothing".  §6.4's
  "finish according to the marker's phase" became "the sweep finishes; the
  phase is advisory"; §6.3's one quoted "only redo 4-5" regression note was
  rewritten without the phrase.  **Re-grep of the five normative sections**
  (§5.B, §6.2, §6.3, §6.4, §6.5) for ``phase``, `第 4–5 步`,
  `跳过第 3 步`, `skip`: **no clause selects a step by phase** — 0 hits for
  "skip step 3" and 0 for "only do 4-5"; every remaining `phase` is advisory
  or a negation ("does not select a step", "does not change the check",
  "does not produce a skip", "does not skip any check", "written before the
  delete", "reset to `confirmed-stopped` on recovery"); `skip` appears only in
  "no skip path" / "not a skip gate" and in `--skip <test>` test names; the
  remaining `第 4–5 步` hits are action names ("can enter 4-5", "only then is
  the 4-5 delete allowed") whose same sentence requires the record check and
  the fresh §7.12 read first.  Labelled history rows (§9-§16, §18,
  §34-§37 and §38 of the dossier) keep the old wording.
- **F2 (medium), the orphan rule is now checkable.**  `INV-ORPHAN` is checked
  at the state level (the sweep may not pass the record check with one record
  and no same-generation marker) and at the transition level (no delete, the
  orphan leave must run with the kind-5 key held, and `scan_delete_by_name` is
  a violation).  The orphan seed is idle, so the shortest witness is
  `scan_begin -> scan_record_check(home present, worker absent, no marker) ->
  leave` with `lock=exclusive` — not the old lock-contention leave.  The new
  `D-name` mutant deletes the surviving record by name and opens that seed with
  INV-ORPHAN; a §6.3 D-i orphan fixture covers the same rule on the plan side.
  The regenerated `design_d_trace.md` carries both traces and
  `design_d_results.json`/`design_d_output.txt` the full 65-cell run.
- **Residual.**  The orphan case is still a *behavioural* residual (§6.5
  residual 4): convergence needs `remove`/`Forget` or the next sweep after a
  re-create.  It is now guarded rather than vacuous.

