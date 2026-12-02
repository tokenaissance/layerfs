# #848 — design D: no new table, the record is the durable state

> A（封条表）已被 D 取代（v9）；本文保留为决策记录。

Status: the model is **closed on every seed** for D and D-sqlite (13/13 each); the old
lock-only proposal (`D-noread`, 11/13 OPEN) and the phase-skipping variant (`D-skip`,
6/13 OPEN) are open; the delete-by-name mutant (`D-name`, 12/13) is OPEN exactly on the
orphan seed through **INV-ORPHAN**, which shows the orphan rule is load-bearing. The
recommendation is **D**, with the preconditions in §5. This file adds a focused model next
to the untouched A model (`archive/a-seal/seal_choice_model.py`, `archive/a-seal/seal_choice_check.py`):
`design_d_model.py`, `design_d_check.py`, `design_d_output.txt`, `design_d_results.json`,
`design_d_trace.md`.

`seal-choice.md`'s "Keep A" answered the lock-only question (B). D is not B: B trusted
the pre-built `MountPlace`; D re-reads the durable record **inside** the name lock, and
that is what closes the interleaving B lost. The A analysis and its model are kept
as-is; this file is the comparison for design D.

## 1. The two designs

### A (v8) — the seal row

`gc_sealed_generation(machine, sandbox, generation, generation_label, generation_ms,
sealed_ms)`, PK `(machine, sandbox)`. `gc_seal_generation` upserts the row and runs the
§7.12 per-generation read in **one transaction**: an empty read commits the seal, a
non-empty or unreliable read rolls back, writes `left(mount-live)` and deletes nothing.
Every named registration reads the row in its own write transaction: placed mounts
compare generations (`Equal`/`RecordedOlder` → `Busy`), place-less ones match by name;
PostgreSQL's `one_message` path carries the same predicate in `mount/insert.sql`
(`$19/$20/$21`). Kind 4 (`hash(catalog, machine, sandbox, generation)`) is taken
session-shared by placed mounts and transaction-exclusive by the seal; kind 5
(`hash(catalog, sandbox)`) is the name-only key every named registration takes
session-shared. SQLite has the `add_gc_seal` step; PostgreSQL moves `SCHEMA_VERSION`
4→5 with the whole v4→v5 chain. The seal is the durable gate; the phase marker may then
be trusted (`intents-ended` skips the §7.12 read on a later scan).

### D — no table: the record is the durable state

Drop the seal table, `gc_seal_generation`, kind 4 and the PostgreSQL v4→v5 chain. Keep
kind 5 = `hash(catalog, sandbox)` (a PostgreSQL session advisory key; a file lock where
there is no advisory key).

- **Registration (every named mount, placed, place-less, `one_message` and
  `register_separately`)**: take kind 5 shared, then **re-read the durable record inside
  the lock**. Refuse (a retryable `Busy`) if the record is missing, unreadable, or names
  a different generation/machine than the mount's candidate place; otherwise insert the
  intent and commit. The pre-built `MountPlace` becomes a hint; the re-read is the
  authority. A place-less mount has no generation to compare: it needs the record
  present and readable, nothing more.
- **Sweep**: take kind 5 exclusive, then read **both** records (the home and the
  worker `record.json`): any present-but-unreadable record → `left(record-unreadable)`,
  **never delete**; both present → the normal path; one present and one absent with a
  **same-generation tombstone/marker** (an unfinished sweep) → continue with the present
  record; both absent → nothing to do, clear the marker; one absent with no such evidence
  → `left`, delete nothing. Then the fresh per-generation Store read (an intent → leave:
  no phase, no delete), then write the phase and delete the present records (worker
  first, then home), then release. On docker this includes the worker record, so the
  sweep's `Forget` runs under the same held key (see §5.2).
- **No durable seal; the phase is a progress marker only.** A later scan never trusts
  `intents-ended`: it always re-does the fresh read (and the record check). A crash
  releases the lock; the delete is idempotent; the next scan re-reads. This is the one
  place where D must be *less* like A than the draft suggests: the A skip path is
  unsafe here (see §2.3, `D-skip`).

## 2. Model

`design_d_model.py` abstracts one name, one generation, one Store, **two durable
records** (the home record and the worker record), one sweep and one registration. The
registration runs on one side (`reg_side`; docker: the worker) and reads only that
side's record; the sweep reads both. `home_*`/`worker_*` (`present`, `readable`, `gen`)
are the durable state and `marker` is a same-generation tombstone/marker (the evidence
of an unfinished sweep); `reread_in_lock` is the registration's only source of
authority. Actions mirror §1. Variants:

| variant | re-read in the lock | later scan may trust the phase |
|---|---|---|
| `D` | yes | no |
| `D-sqlite` | yes (same shared/exclusive lock, freed on a crash) | no |
| `D-skip` | yes | **yes** (the A skip path) |
| `D-noread` | **no** (the pre-built `MountPlace`, i.e. B) | no |

Seeds: `plain`, `pre_shared` (a registration already holds the key), `intent_live`
(a committed mount), `deleted` (the sweep has deleted and unlocked), `crashed_phase`
(a crash between the phase and the delete), `crashed_deleted`, `unreadable`,
`unreadable_locked` (the sweep is at the record check; the registration side is
readable), `place_less`, `mismatch` (a G mount against a G+1 record), plus the
two-record crash tails: `worker_deleted_home_present` and
`home_deleted_worker_present` (one record deleted, the other plus the marker remain;
the next sweep must finish) and `worker_deleted_home_present_orphan` (the same shape
without the marker: the sweep must leave). The check is exhaustive BFS, with shortest
counterexample traces; it checks state invariants (INV9: a live intent with both
records gone; INV2: a commit between the fresh read and the delete; INV1: a commit
without a present re-read; INV-R: a refused registration left an intent; INV3: the
marker beside a live intent with both records gone; INV-ORPHAN: the sweep passed the
record check with one record present, the other absent and no same-generation marker)
**and** transition invariants (INV-DEL: the delete ran under a live intent; INV-STALE:
the insert committed on a side whose record was gone; INV-PHASE: `intents-ended`
written after a non-empty read; INV-ORPHAN: a delete ran with one record present and
no same-generation marker, the orphan leave did not run with the kind-5 key held, or
`scan_delete_by_name` removed the surviving record).

`python3 design_d_check.py --variant all --seed all` (full output in
`design_d_output.txt`):

| variant | closed / open (of 13 seeds) | first open |
|---|---|---|
| **D** | **13/13** | — |
| **D-sqlite** | **13/13** | — |
| D-skip | 7/13 closed, 6/13 OPEN | INV-DEL (crash between phase and delete, then the skip deletes under the live intent; the reverse two-record seed opens too) |
| D-noread (B) | 2/13 closed, 11/13 OPEN | INV-STALE (the late registration commits after its record is gone) |
| D-name | 12/13 closed | INV-ORPHAN (the mutant deletes the surviving orphan record by name; `scan_begin -> scan_delete_by_name(home)` on `worker_deleted_home_present_orphan`) |

D's state counts: `plain` 166 states/depth 16, `pre_shared` 166/19, `intent_live` 195/20,
`deleted` 45/8, `crashed_phase` 122/14, `crashed_deleted` 34/7, `unreadable` 23/6,
`unreadable_locked` 17/6, `place_less` 166/16, `mismatch` 139/14,
`worker_deleted_home_present` 83/13, `home_deleted_worker_present` 101/13,
`worker_deleted_home_present_orphan` 23/6 (the `via` tag in the state key explains the
small growth). D-sqlite matches D exactly: the lock's
backend does not change the interleavings, only the lock's lifetime (a crash frees it).

### 2.1 The decisive interleaving that defeated B, defeated

B's trace, exactly the one that defeated it — the sweep deletes, unlocks, the late
registration takes the shared key and commits the pre-built place (`D-noread`, seed
`plain`):

```
scan_begin -> scan_record_check(both present) -> scan_fresh_read
-> scan_phase(intents-ended) -> scan_delete_worker -> scan_delete_home -> scan_unlock
-> reg_take_name_shared -> reg_prebuilt_place -> reg_insert_commit
                            # intent=true, records=absent -> INV-STALE/INV9
```

D, same prefix, with the re-read moved inside the lock (`D`, seed `place_less`; the
placed seed `deleted` is the same trace without the sweep prefix):

```
scan_begin -> scan_record_check(both present) -> scan_fresh_read
-> scan_phase(intents-ended) -> scan_delete_worker -> scan_delete_home -> scan_unlock
-> reg_take_name_shared -> reg_reread_in_lock(own side absent) -> reg_refuse
                                        # intent=false, records=absent
```

The refused registration leaves no intent, the phase is not a lie (nothing was deleted
under a live mount), and INV2 is unreachable: while the sweep is between its fresh read
and its delete it holds the exclusive, so no registration can commit there. `design_d_trace.md`
has both traces in full.

### 2.2 Registration first

Two safe orders, both covered:

- the registration holds the shared key when the sweep starts: the sweep's try-exclusive
  fails and it leaves — `scan_begin(mount-live) -> leave`, no phase, no delete
  (`D`, seed `pre_shared`);
- the registration commits and releases before the sweep starts: the sweep takes the
  exclusive and its fresh read returns non-empty, so it leaves — `reg_take_name_shared ->
  reg_reread_in_lock(present) -> reg_insert_commit -> scan_begin ->
  scan_record_check(both present) -> scan_fresh_read(seen)` (`D`, seed `plain`).

### 2.3 Crash, the stale phase, and why the skip path must go

A crash between the phase and the delete leaves `phase=true`, the record present and the
lock free. A later registration re-reads the still-present record and commits (legal: the
record is there). The later scan, under D, takes the key again and re-reads; the intent is
seen and it leaves:

```
D / crashed_phase: reg_take_name_shared -> reg_reread_in_lock(present) -> reg_insert_commit
-> scan_recover_begin -> reread -> scan_record_check(both present) -> scan_fresh_read(seen)
```

`D-skip` is the counterexample that forces the skip path out of the plan: trusting
`intents-ended` after the crash deletes the record under that live intent
(`scan_crash -> reg_take_name_shared -> reg_reread_in_lock(present) -> reg_insert_commit
-> scan_recover_trust_phase -> scan_delete_worker` → INV-DEL). A may skip because its seal
is durable and was committed transactionally *before* the deletes; D's phase is not, so
D must always re-read before deleting. On recovery, reset a stale phase to
`confirmed-stopped` when the re-read is non-empty (the same atomic RMW the legacy reset
already does) — the model needs the reset only for tidiness; the safety comes from the
re-read.

### 2.4 Place-less and unreadable

- Unreadable record: the sweep reads both records and writes `left(record-unreadable)`
  when a **present** one is unreadable, leaving them (`scan_record_check(unreadable) ->
  left`); a mount's re-read refuses when its **own** side is unreadable
  (`reg_reread_in_lock(own side unreadable) -> reg_refuse`). No delete, so no race.
- Place-less: a record that is present supplies no generation to compare; a missing one
  refuses. After the sweep's delete the place-less late mount is refused exactly like a
  placed one (the seed `place_less` trace above).
- Generation mismatch: a placed G mount against a G+1 record refuses
  (`reg_reread_in_lock(generation mismatch) -> reg_refuse`); the re-created Sandbox's own
  mounts re-read G+1 and are admitted. This is a real improvement over A's name-only seal
  lookup: a generation-less (bare/forwarded) mount of a re-created name is refused by A's
  old row until something clears the seal, which the v8 plan never does.

### 2.5 What "closed" means

For all 13 D seeds the BFS finds no state violating INV1/INV2/INV3/INV9/INV-R/INV-ORPHAN,
and no transition violating INV-DEL/INV-STALE/INV-PHASE/INV-ORPHAN.  The orphan seed is
closed with the leave at the record check itself (`via=orphan-check`, the kind-5 key held,
`lock=exclusive` in the state before the leave), not with the lock-contention leave. In particular: no reachable state has
**both records deleted** beside a live intent, no transition deletes the record under a live
intent, no refused registration leaves an intent, and no commit lands between the sweep's
fresh read and its deletes. A stale `phase=true` beside a live intent **is** reachable —
only as the crash artifact of §2.3, written *before* that intent — and it never reaches a
delete without a fresh read; that is exactly why the skip path is removed.

### 2.6 The two-record crash tail

The sweep deletes the worker record first, then the home record, both inside the held
key.  A crash between the two leaves one record, the marker and no lock.  The next
sweep reads **both** records: one present, one absent, and the same-generation marker
present -> it continues with the present side (fresh read -> phase -> delete that
record) instead of leaving.  `D`, seeds `worker_deleted_home_present` and
`home_deleted_worker_present`: both closed, both traces in `design_d_trace.md`.
Without the marker the same shape must leave
(`worker_deleted_home_present_orphan`): an orphaned record is not evidence of an
unfinished sweep.  That is the one new residual of the two-record rule (dossier §6.5,
residual 4), and INV-ORPHAN now makes it checkable: the seed is idle (no registration
holds the key), so the shortest witness is
`scan_begin -> scan_record_check(home present, worker absent, no marker) -> leave` with
`lock=exclusive` — never `reg_take_name_shared -> scan_recover_begin(mount-live) ->
leave`.  The `D-name` mutant deletes the surviving record by name and opens the same
seed with INV-ORPHAN.

## 3. Cost

| | A (seal table) | D (no table) |
|---|---|---|
| schema | 1 table, 6 columns | **none** |
| SQLite | `add_gc_seal` additive step, `GC` + expected-table entry, DDL fragment, `add_gc_seal()` call in `config/sqlite.rs`, migration test | a **file lock** on a filesystem both the registering daemon and the sweep open (shared by the registration, exclusive by the sweep, held across the fresh read + phase + deletes); no schema, no migration |
| PostgreSQL | `SCHEMA_VERSION` 4→5, `TABLES` 27→28, `POSTGRESQL_LATEST`/`PHASES`/`format_of`/`refusal`/`evidence`, `POSTGRES_SCHEMA_4`, `OUTDATED`/`upgradable_store`/`From`, frozen v4/v5 SQL, `columns.txt`, `V4_*`/`V5_*`, step 4→5 + chain, upgrade tests | **none**: kind 5 is an advisory key; no statement map, no bootstrap change |
| Store code | statement map put/get, `gc_sealed_generation_get` in `insert.sql` (`$19/$20/$21`), `register_in` seal read, `gc_seal_generation`, kind-4 + name-only kind-5, seal lookup + legacy reset + skip path | kind-5 only (both paths), a re-read + key take in the registration, **no** `insert.sql` predicate, no seal lookup, no kind-4, no skip path |
| mount latency | one extra row read inside the existing registration transaction | +1 store round trip on the PostgreSQL `one_message` path (the key must be taken in a separate statement before the daemon can read the record; `one_message` can then re-enter the same shared key) — or every named mount falls back to `register_separately`; SQLite: a file read, no round trip |
| lock hold | the seal transaction is short; the deletes run **outside** the key, so a hung `Forget`/`remove_dir_all` does not block mounts (the committed seal refuses them fast) | the sweep holds the name key **across the fresh read, the phase and the record deletes** (incl. the worker `Forget` on docker and `remove_dir_all`); a hung sweep makes every named mount `Busy` for that period (the try-lock is non-blocking, so no hang) |
| semantics | durable gate, sound skip path; a generation-less mount of a re-created name can be refused by the stale row | the record is the gate; the phase is advisory; a re-created record admits the new mount; the delete must always re-read |
| failure mode | seal is transactional and survives a process crash | a crash between phase and delete is repaired by the next scan's re-read; a **lost PostgreSQL session while the sweep keeps deleting** releases the session key early (the process does not die) — the model does not cover it; A's xact seal does not have this window |

The PostgreSQL and SQLite work that dominates A's diff (the v4→v5 chain, frozen SQL,
`columns.txt`, upgrade tests, the SQLite additive step) simply disappears under D. D pays
in the registration path (one extra read/round trip) and in the sweep's longer lock hold.

## 4. Feasibility — where the registration runs

1. **The daemon.** The registration (`register_mount` → `one_message` /
   `register_separately` → `register_in`) runs in the Store daemon. On native the daemon
   and the record are on the home; on docker the daemon runs in the worker and its
   `Host.home` is the **worker's root** (`route/machine/call.rs:299-304`; the record
   discovery doc says "in the home on `native` and under a worker's root on every other
   machine"). The worker record is a real, durable, per-generation record
   (`SandboxRecord::read_in`, `record/sandbox.rs:237-241`); `mount_place` already reads
   it there (`machine/serve.rs:186`). So the re-read **can** run where the registration
   runs, but on docker it is the *worker* record, not the home record. This is the one
   correction D needs: **read the record of the side that registers, and delete that same
   record inside the key**. The home record is deleted later by the home; it is the
   worker record that a worker-side registration can race against, so the worker `Forget`
   must run inside the sweep's exclusive section too (the sweep can hold the session key
   across the machine call; if `Forget` cannot be called under it, D does not close on
   docker and A is the fallback).
2. **`MountPlace`.** It is built before the lock in the caller
   (`machine/serve.rs:186`) and sent in the bind request; it must become a hint. The
   daemon that holds the key should re-read the record and compare machine/generation
   with the hint, refusing on a difference; a completely place-less intent only needs
   presence/readability. The record directory (or the home the daemon already has) must
   reach the registration code: the store-service `bind/run.rs:217` has the request, not
   `host.home`, so either the bind request carries the record directory or the daemon
   resolves it before registering. This is a small protocol/plumbing change, not a schema.
3. **`one_message`.** It is one pipelined message: keys, probe, conflict scan, insert,
   `COMMIT` and markers (`gc/admission/mount.rs:1-16`). It cannot read a file inside the
   message. D therefore needs the shared key taken **before** the message (one extra
   statement/round trip), the daemon's re-read, then the message (which re-enters the
   shared key; session keys are reentrant per session). Or every named mount goes through
   `register_separately`, where the re-read fits between the key take and the write
   transaction with no extra round trip. Either way, `one_message` is no longer a single
   round trip for named mounts; that is D's main latency cost. The level taken before the
   message must be given back after it (session keys are counted per take), or the mount's
   release leaks one level.
4. **SQLite file lock.** `flock` is advisory, whole-file, shared/exclusive; the home's
   helpers are non-blocking try (shared and exclusive) plus a blocking exclusive
   (`layerfs-home::lock::flock`); the registration can use the non-blocking shared try
   (a failed take is `Busy`); add a blocking shared helper only if it is meant to wait. A lock is held
   per open file description, released when the process dies, and inherited by a forked
   child until `exec` (the code's explicit `unlock` exists for that reason), so the
   registration must take it in the daemon process itself, not in a forked helper that
   execs. **The home `.reconcile` lock is not sufficient on docker + SQLite**: the daemon
   is in another container and cannot see the home's file — the same trap
   `seal-choice.md` found for `B-sqlite`. Put the lock where both sides open the Store
   (the SQLite Store's directory, which the daemon and the sweep both open) or, if the
   Store directory is not shared, D cannot close this backend and A's single-writer seal
   is the fallback. The `.reconcile` scan-winner lock is a different lock; it is held for
   the whole 30 s scan and must not be reused as the registration lock.
5. **PostgreSQL advisory lifetime.** The session key is `pg_try_advisory_lock` (non-
   blocking, all-or-none, one statement; `gc_lock_session.sql`), held until unlock or
   session end. D's sweep needs a **session-exclusive** key (not the xact one A uses),
   because the deletes are filesystem/`Forget` steps outside a transaction. A crash ends
   the session and frees it; a lost connection frees it on the server while the process
   may keep deleting — a residual window A's transactional seal does not have. The
   registration's shared take is also non-blocking: meeting the exclusive returns `Busy`
   (retryable), it does not wait, so no deadlock and no unbounded mount wait.
6. **Lock order.** D drops kind 4, so the order is the existing scope keys 1–3, then
   kind 5 (the registration) or kind 5 alone (the sweep). Every take is a try, so a
   failure is `Busy`/leave, not a wait; there is no cycle with kind 2/3 and no kind-4
   edge left. `register_in`'s keys are taken in one statement, kind 5 last in the vector;
   the sweep takes only kind 5, so it cannot be the "holds 5, waits for 2" side.

## 5. Recommendation

**D.** The model is closed on both backends, and it removes the whole table + migration
surface that is A's largest and riskiest edit. The conditions are non-negotiable:

1. **The re-read is of the record of the side that registers**, inside the key, and the
   sweep reads **both** records and deletes the ones that are present inside the key
   (on docker: the worker record via `Forget`, then the home record, all under the held
   key). Reading the home record only is not implementable in the worker daemon and
   leaves the worker-side race open; reading one side only cannot finish a crash tail
   where the other side is the one still there.
2. **No skip path.** `intents-ended` is advisory; every delete re-does the record check
   and the fresh read. A stale phase after a crash is reset on recovery.
3. **The SQLite lock is visible to both sides** (the shared Store directory, not the
   home's `.reconcile` alone on docker). If that is not true for a deployment, use A on
   that backend.

If 1–3 cannot be met, **A** remains the fallback: its seal is transactional and needs no
cross-container file lock. If they can, D is the better plan: same closure, much smaller
diff, no version chain, and no stale-generation seal to refuse a re-created name.

## 6. Exact plan edits (D)

Remove from `docs/issues/2.0-mine/848-analysis.md` (and the implementation lists):

- **§6.5** the whole seal contract: the `gc_sealed_generation` table (§6.5 first bullet,
  §36 "schema 上线" table DDL and columns, `gc.sql`), `gc_seal_generation` and its
  `provider.write` fresh-read transaction, the `sealed.rs` module, the statement map
  put/get (`gc/sealed_generation/{put,get}.sql`), the `insert.sql` `{sealed}` predicate
  and binds `$19/$20/$21`, the `register_in` seal read, the kind-4 key and its lock-order
  paragraph, the legacy reset (keep the marker reset for a stale phase only), and the
  skip path ("phase 与 delete" bullet).
- **§36 "schema 上线"** entirely: SQLite `add_gc_seal` (step, expected table, DDL
  fragment, `config/sqlite.rs` insert, migration test) and the PostgreSQL v4→v5 chain
  (`SCHEMA_VERSION`, `TABLES`, `POSTGRESQL_LATEST`, `PHASES`, `format_of`, `refusal`,
  `evidence`, `POSTGRES_SCHEMA_4`, `OUTDATED`, `upgradable_store`, both `From`s, frozen
  v4/v5 SQL, `columns.txt`, `V4_*`/`V5_*`, the 4→5 step and chain, the upgrade tests,
  `diagnostic/expected.rs` version 4→5). Also remove the `gc_seal_generation` entries in
  §7's file lists (the catalogue method, `layerfs-store-service/history/gc_admission.rs`)
  and the "seal 的 put/get ... tests" entries.
- **§37** the seal/one-message/place-less findings that only exist because of the seal
  (`mutant:seal-one-message`, `mutant:seal-place-less`, `mutant:seal-register`,
  `mutant:no-name-key` remains only for the kind-5 rule); the "kind 4 在 kind 5 之前"
  lock-order claims; the `mutant:pg-version-chain` note.
- **§5.B step 2** the seal/`gc_seal_generation` sentence; **§6.2(2)** the "seal 写成"
  prerequisite and the skip-step-3 sentence; **§6.4** the seal paragraph and the
  "同代 seal" skip condition; **§6.3** the seal serialization/legacy/skip fixtures
  (replace with the D fixtures below).

Add:

- **§6.5** a "design D" contract: kind 5 = `hash(catalog, sandbox)` (name-only) taken
  session-shared by every named registration **before** the re-read and session-exclusive
  by the sweep **before** the record check, the fresh read, the phase and the deletes;
  the registration re-reads the record of its side (`reread_in_lock`) and refuses on
  absent/unreadable/generation-or-machine mismatch; the record delete of the registering
  side happens inside the exclusive; unreadable → `left`, never delete; the phase is
  advisory, no skip.
- **§5.B steps 2/3/5** the order: take exclusive → record check → fresh Store read →
  (intent seen: leave) → phase + delete (worker `Forget` and home record) → release; and
  the delete is always preceded by the re-read.
- **§6.4** the completion definition without a seal: the phase is written only inside the
  key, and a stale phase is reset on recovery.
- **§6.3** the D fixtures: (a) registration-first (shared held) → sweep leaves, no phase,
  no delete; (b) sweep-first → late registration re-reads absent → `Busy`, Store has 0
  intents, no Workspace record; (c) place-less late registration → same refusal; (d)
  unreadable record → `left(record-unreadable)`, record kept, mount refused; (e)
  generation mismatch / re-created G+1 → old G mount refused, new G+1 mount admitted;
  (f) crash between phase and delete → next scan re-reads, sees the live intent, leaves,
  resets the phase; (g) SQLite: the file lock is in the shared Store directory and a
  worker-side registration is excluded by the sweep's `Forget`; (h) the PostgreSQL
  one-message path: the key take precedes the message, the re-read happens between, and a
  re-read failure aborts the mount without an intent; (i) two records: a crash between
  the worker delete and the home delete (and the reverse) -> the next sweep continues
  from the record that is still present and finishes; the same shape **without** the
  same-generation tombstone/marker -> `left`, the orphan is kept.
- **§37 / implementation lists** the D code: `advisory_keys` adds kind 5 for intents with
  `sandbox.is_some()` (both placed and place-less), the registration's key take and
  re-read, the bind request/daemon plumbing for the record directory, the sweep's held
  key across the deletes, the SQLite shared-lock helper and its file, and the tests.
- **§7** the D tests: the model (`design_d_model.py`/`design_d_check.py`) and the
  fixtures above; no migration tests.

Keep: kind 5 (already in v8), the §7.12 per-generation read (still needed for the fresh
read and the intent end), the tombstone, the phase marker (now advisory), the home/worker
delete order, and the A model/results for comparison.

## 7. What the model does not cover

One registration (not concurrent registrations), one Store (not the multi-Store sweep),
two records with the deletes as two steps (a real crash between them leaves one record
plus the marker, §2.6), and the phase write and the delete as separate steps (a real
crash between them leaves the stale phase §2.3 handles). It does not model the worker
`Forget` round trip, the Store-dir lock on SQLite, PostgreSQL session loss while the
sweep continues, `remove` / `reclaim_daemon` (which are allowed to discard live mounts),
or the real `flock` on NFS.
The model proves the interleaving, not the wiring; §4 is the wiring checklist.
