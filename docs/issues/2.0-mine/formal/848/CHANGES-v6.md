# v6: the real completion seal, the legacy reset, and the skip path

v6 answers the round-27 review of v5.  The review has one HIGH and two MEDIUM
findings; all three are accepted.  The most important consequence: **v5's
option A is withdrawn.**  It assumed that the same-generation tombstone makes
Store admission refuse a new mount.  That gate does not exist.

## 1. HIGH: the admission gate does not exist; the seal is now a Store row

### 1.1 What v5 assumed, and why it is false

v5 wrote `intents-ended` only after the same-generation `sandbox-retired`
tombstone (`phase_tombstone`) and modelled `post_phase_mount` as *refused*
whenever that tombstone existed.  The code does not do that:

- `liveness` (`core/crates/layerfs-history/src/admission/authority.rs:254-273`)
  compares a **recorded intent** with the place view.  It never compares a
  *new* placement with the tombstone.
- the place view is built and installed only for the exclusive removals named
  in `ADMITTING = ["branch.remove", "project.hide_path"]`
  (`control/crates/layerfs-store/src/admin/route/place_view.rs:23-35`).
- `register_in` (`engine/crates/layerfs-persistence/src/gc/admission/intents.rs:522-540`)
  calls `validate_mount` (scope existence only, `:496-519`) and
  `conflicts_for` (the intents it conflicts with); it never asks whether the
  *new* `(machine, sandbox, generation)` is retired.
- a mount bind (`engine/crates/layerfs-store-service/src/workspace/bind/run.rs:190-217`)
  is not an admitting call, and `MountPlace`
  (`engine/crates/layerfs-protocol/src/daemon/request.rs:430-499`) has no
  `retired` field.

The tombstone does make **old** intents `Dead` for a later removal; it does
not refuse a new mount.  So a mount whose registration commits after the
phase is admitted, the marker lies, and steps 4-5 delete the worker/home
records while a live intent exists.  The v5 audit's "0 admitted post-phase
mounts" was an artefact of the invented gate, and `mutant:marker-substitute`
was its only witness.

### 1.2 Chosen seal: C', a Store-side sealed generation checked inside the mount's own registration transaction

Of the three sketched options, **(C)** is the right shape - the retired value
must be seen by the mount's own registration transaction - but a home value
carried in `MountPlace`/the bind frame is not enough: the frame is built
before the tombstone and the check would be a TOCTOU.  The seal is therefore a
**Store row**, and the check is inside the registration's own write
transaction; the sweep writes the row in the same transaction as its fresh
generation read.

1. **Schema.** New table `gc_sealed_generation(machine TEXT, sandbox TEXT,
   generation TEXT, sealed_ms BIGINT)`, primary key `(machine, sandbox)`.  One
   row per Sandbox name per machine; a re-created Sandbox mints a newer
   generation and does not match the old row.  DDL goes in the GC schema of
   both backends (`engine/crates/layerfs-persistence/sql/sqlite/...` and
   `sql/postgresql/...`), in the SQLite additive step
   (`backend/sqlite/schema.rs::add_gc`/`GC` + the expected-table list) and
   the PostgreSQL bootstrap, and in the statement maps
   (`backend/sqlite/history.rs`, `backend/postgresql/history/mount.rs`).
2. **One transaction for seal + read.**  New Store-service call
   `gc_seal_generation(machine, sandbox, generation)` runs one
   `provider.write`: it upserts the seal row and then performs the section
   7.12 per-generation read.  A complete empty read commits the row; a
   non-empty/uncertain read returns it and **rolls the row back**, so the
   sweep leaves with `left(intent-live|place-less|store-read-uncertain)` and
   no phase.  (`mount_intents::end` then runs against the same generation.)
3. **Refusal inside registration.**  `register_in` gains, for a placed Mount
   (`sandbox` + `machine` + `sandbox_generation` all present), a lookup of the
   seal row **in the same write transaction** as the intent insert: a
   `compare_place(intent_generation, sealed_generation)` of `Equal` or
   `RecordedOlder` refuses with `HistoryError::Busy` (control code `Busy`,
   detail naming the sealed generation); no row is inserted and no mount
   happens.  A private/place-unknown bind (`MountPlace::default()`) has no
   place and is unaffected, as are binds of a re-created generation.
4. **Serialization (why the two transactions cannot interleave).**
   - SQLite: both are `provider.write` transactions, and the backend has one
     writer.
   - PostgreSQL: the mount's one-message admission
     (`gc/admission/mount.rs::one_message`) runs in `Mode::Admit` and does
     **not** take the publication lane row, so the seal transaction also takes
     a **generation-scoped advisory key** (new key kind `4`, id =
     `hash(machine NUL sandbox NUL generation)`) **exclusively,
     transaction-scoped** (`gc_lock_xact_exclusive`); `advisory_keys` adds the
     same key **shared, session-scoped** to every placed mount, beside the
     Store/project/Branch keys it already holds.  The two takes conflict:
     - mount registration first -> it holds the shared key, the sweep's
       exclusive take fails (`pg_try_advisory_xact_lock`), the sweep leaves
       with `left(mount-live)` and never seals or deletes;
     - sweep first -> the mount's key statement fails, the registration is
       refused; after the seal commits, a later mount takes the shared key
       and then reads the committed row, which refuses it.
     A live mount of the generation (its session key is held until unmount)
     therefore also blocks a retire: correct, because the Sandbox is not lost.
   - The row is the **durable** evidence: the sweep's transaction releases
     its xact key at commit, so a post-phase registration is refused by the
     row, not by a held lock.
5. **Phase and delete.**  `intents-ended` is written only after the seal
   commits (the same transaction as the empty read) and after the home
   tombstone.  The home delete re-reads the same-generation seal and
   tombstone; with them, a marker already `intents-ended` may skip step 3
   (the skip path), because the seal refuses every new registration and the
   intent set the seal read saw is final.  Without the seal the pre-seal code
   (v5) needed the fresh read before every delete; that requirement is now the
   fallback guard, not the seal.
6. **Legacy reset (finding 2).**  A marker `intents-ended` whose
   same-generation seal (or tombstone) is absent is *not evidence*.  The
   selector atomically resets the phase to `confirmed-stopped` in the marker
   RMW and redoes steps 2-3 with a fresh sealed read.  This is the fix for
   "tombstone missing -> redo step 2": redoing step 2 alone would rewrite the
   tombstone and leave the stale phase `intents-ended`, so the skip-step-3
   precondition would be met and the delete could run over a live intent.  The
   delete also requires `tombstone == (generation, machine)` and the seal.
7. **Skip path (finding 3).**  The model now models the plan's
   "phase == `intents-ended` skips step 3 and redoes only 4-5": the delete no
   longer demands `fresh_read == complete-empty` when the seal is present.
   `--audit` counts those deletes and asserts each has the same-generation
   seal and tombstone; the `stale` plan scenario reaches one.  The pre-seal
   guard remains the fallback when `seal_delete` is off.

### 1.3 Why the interleaving is closed

The seal transaction and a mount's registration transaction are total orders
on the same Store key/row (SQLite single writer; PostgreSQL lane for writes
plus the generation advisory key for the fast path).  If the registration
commits first, the sweep's read sees its intent and rolls the seal back
(`intent-live`, no phase, no delete).  If the seal commits first, the
registration reads the sealed generation and is refused.  There is no third
order in which a mount is neither seen by the read nor refused.  The model
represents exactly this: `scan_reread(complete-empty, seal)` and
`post_phase_mount` are single transitions that both access `seal`, and
`_intent_reappears` is disabled once the seal matches.

### 1.4 Cost

- one new table + DDL + migration step in **both** backends, and the
  statement-map entries;
- one extra `provider.write` per retire (the pure read becomes seal+read);
  it contends with the Store's writer lane for that one transaction;
- one PK lookup per placed mount registration, plus one shared session
  advisory key on PostgreSQL;
- a live mount of the generation makes the retire leave with
  `left(mount-live)` and retry (correct, but a behavior change from a blind
  retire);
- the legacy reset costs one marker RMW for a phase that predates the seal
  (rare, bounded to the migration window).

### 1.5 Rejected alternatives

- **(A)** a Store-scoped exclusive key across the fresh read *and* the home
  delete.  On PostgreSQL the existing Store key is already held shared by
  every live mount, so the exclusive take would fail for every lost Sandbox
  that still has another live mount; a session lock held across the home
  delete is a new lease protocol, and SQLite has no session keys at all.
- **(B)** a `DELETE ... WHERE NOT EXISTS` on the sweep's delete.  The rows the
  sweep deletes are the worker/home `record.json` files and the worker
  directory - not Store rows - so there is nothing to condition in SQL.  The
  only Store SQL delete is `mount_intents::end`, which is the *effect*, not
  the guard; making it conditional does not stop a new registration.

## 2. MEDIUM: legacy marker-only recovery

- the selector resets an unsealed `intents-ended` phase to
  `confirmed-stopped` (atomic marker RMW) and redoes steps 2-3 with a fresh
  sealed read (finding 2, above);
- the delete requires `tombstone == (generation, machine)` **and** the
  same-generation Store seal;
- new plan scenario `legacy` (v4 marker: `intents-ended`, no tombstone, no
  seal, record and worker present) and mutant `legacy` (the reset off);
- dossier section 6.3:308 (the removed v4 rule "tombstone failed but intents
  ended -> write marker `intents-ended` and delete worker") is rewritten;
- the `.reconcile`-unwritable variant of sections 6.4/6.5 is dropped: it kills
  the marker write too, so "marker stays `confirmed-stopped`" is
  unconstructible; only the `sandbox-retired`-as-a-file variant is kept.

## 3. MEDIUM: the model did not model the plan's skip step 3

- the delete's guard is the seal, not a fresh read (`seal_delete`); the skip
  path is reachable in `stale` and modelled;
- `--audit` counts the skip-path deletes, the seal refusals, the legacy
  resets and the phase's seal/tombstone/fresh-read guards;
- the plan `stale` seed now carries the seal (the crash window leaves both
  the seal and the tombstone), so the skip path is exercised from a real
  crash-window state.

## 4. Model changes

- `State.seal` (the Store row) and `State.seeded_legacy` (the labelled
  v4 seed); the refusal is an idempotent no-state-change transition;
- new fix keys `phase_seal`, `seal_write`, `seal_register`, `seal_delete`,
  `legacy_reset`; mutants `seal`, `seal-register`, `legacy`;
- `_scan_reread` writes the seal only with the same-generation tombstone and
  a complete-empty read; `_scan_phase` needs the seal; `_scan_delete_home`
  needs the seal+tombstone and reports a live intent at the delete as INV3;
- `_scan_begin` performs the legacy reset; `_intent_reappears` is closed once
  the seal matches; `act_post_phase_mount` has **no invented gate** (the
  tombstone is irrelevant; the seal decides);
- new `legacy` scenario; `stale` seeds the seal.

## 5. Verification

`archive/a-seal/check.py --audit` (94,395 guarded transitions, 11 plan scenarios):

```text
lost phase path: scan_begin(sel=1,machine) -> scan_tombstone(gen=1) -> scan_reread(complete-empty, seal) -> scan_phase(gen=1)
scan_phase needs fresh_read=complete-empty, the same-generation tombstone and the same-generation Store seal (9,958 phase transitions);
post_phase_mount is refused by the seal (37,575 refusals); an unsealed post-phase mount is admitted only on the labelled legacy seed (1 admitted, all seeded);
the sealed skip path deletes without a step-3 read (2,475 deletes, all with seal+tombstone);
the legacy reset fires 2 time(s) and sets confirmed-stopped;
PASS: no guarded transition was reachable without its guard.
```

`archive/a-seal/check.py --variant all --max-depth 40 --max-states 400000` (3m06s):

- **plan**: 17 scenarios, all exhausted, **252,579 states / 1,293,016 edges**,
  no INV1-INV8 violation and no liveness wedge.  New `legacy`: 902 states,
  3,774 edges, exhausted, no violation.  `stale` (which now takes the sealed
  skip path) drops to 3,475 states.
- **tree**: 8 scenarios, 166 states; INV1 (`worker_start`,
  `forget_unread`, `reclaim`, remove tail), INV3 and INV6 (`reclaim_daemon`)
  unchanged.
- **mutants**: `mutant:seal` (stale 10 states / 9 edges, INV3 at depth 1 via
  `post_phase_mount(admitted)`; lost 29/53, INV3 at depth 4), `mutant:seal-
  register` (stale 11/10, INV3 depth 1; lost 388/938, INV3 depth 5 via the
  admitted post-phase mount), `mutant:legacy` (27/40, INV3 depth 2 via
  `scan_begin -> post_phase_mount`).  All other mutants are unchanged in
  kind; `mutant:phase-isolated` reaches the depth-24 cap with no violation
  (dominated, not exhausted).

## 6. Remaining assumptions (unmodelled)

Carried over from v5, plus:

- the **real** transaction ordering: the model represents the seal and the
  registration as atomic on one state component; the real SQLite single
  writer / PostgreSQL lane + generation advisory key is the implementation of
  that atomicity, and the model does not prove the backend's lock semantics;
- the seal row's migration on an existing Store (the additive SQLite step and
  the PostgreSQL bootstrap) is not run by the model;
- `compare_place` is reduced to `<`, `>`, equality; `Foreign`/`Unordered`
  token parsing is not modelled;
- the place view for the exclusive removals is unchanged (`ADMITTING`);
  `MountPlace`/the bind frame gain no `retired` field;
- the read is one snapshot, not the full `op_id` keyset; the seal row is one
  row per `(machine, sandbox)`, so a second generation's retire overwrites
  the first (safe: the new generation does not match the old row, and the
  sweep of the old generation is already complete).
