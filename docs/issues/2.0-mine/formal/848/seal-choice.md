# #848 — `gc_sealed_generation` vs a lock-only seal

> A（封条表）已被 D 取代（v9）；本文保留为决策记录。

> **Update (design D, round 30):** [design-d.md](design-d.md) evaluates the no-table design
> D — the record is the durable state and the registration re-reads it **inside** the name
> lock. Its model is closed on both backends and it is recommended there, with three
> preconditions. The comparison below answers the *lock-only* question (B) and stands as
> the A cost/semantics baseline; its "Keep A" conclusion is **superseded for D**, not for B.

**Keep A over B. Short answer to "真的要加新表吗": for B, yes — a session advisory
key cannot outlive the sweep. Define kind-5 over `(catalog, sandbox)`, not `(machine, sandbox)`.
If the migration is the objection, the only no-new-table alternative is a typed seal row inside an
existing table (`gc_intent`/`gc_op`) with a unique key and the same registration read — that is A
with a worse schema, not B.**

## Designs
**A (v8).** `gc_sealed_generation(machine, sandbox, generation, generation_label, generation_ms,
sealed_ms)`, PK `(machine,sandbox)`. `gc_seal_generation` upserts the row and runs the §7.12 fresh
read in one transaction (empty commits, non-empty rolls back); `register_in` reads the row in its own
write transaction (place-independent; by name when machine is NULL); PostgreSQL `one_message` gets
the same predicate in `insert.sql`. Kind-4 (generation) and kind-5 (name) keys: mount session-shared,
seal transaction xact-exclusive. PG v4→v5.

**B (lock-only).** No table. The sweep holds a name-scoped session-exclusive key from before the
fresh read through the phase and the record deletes; every named registration takes it
session-shared. A conflict gets `Busy` (or waits).

## Model result
New focused model, v7 A model untouched: `archive/a-seal/seal_choice_model.py`, `archive/a-seal/seal_choice_check.py`.
`python3 archive/a-seal/seal_choice_check.py --variant all --seed all`:

| variant | result | witness |
|---|---|---|
| **A** seal + name key (v8) | **closed** (35 states, all seeds) | — |
| A4 seal + kind-4 only (round-28 text) | open, INV2 | `reg_read_seal(absent) → scan_seal(empty) → commit` |
| A-sqlite seal + one writer | **closed** (18 states) | — |
| **B** name key, Busy or wait | open, INV3/INV9 | `scan → read(empty) → phase → delete → unlock → reg_shared → commit` |
| B-sqlite home flock only | open, INV2 | `reg_no_home_lock → scan(flock) → read → reg_commit` |
| B-null machine in the key | open, INV2 | place-less `machine=NULL` cannot form the key |

The v7 model has no key-acquisition state, so it cannot see the A4 race; its audit still passes
(`archive/a-seal/check.py --audit`, 94,405 transitions).

**Decisive interleaving (B).** The registration begins before the sweep but reaches the Store after
the sweep releases:

```
scan_begin(name-exclusive) → scan_fresh_read(empty) → scan_phase(intents-ended)
→ scan_delete_records (records gone) → scan_unlock
→ reg_take_name_shared → reg_insert_commit   # live intent, phase=true, records=false
```

`intents-ended` is then a lie and #748's terminal state is back. No lock-only fix closes this: a
session lock is not durable and has no effect after release. A's seal is the only state the
registration can still read; it reads it in its own transaction and gets `Busy`.

B **does** close the narrow window while held: registration first → the shared holder makes
`scan_begin` leave (or the read sees the intent); seal first → `try_shared` fails and the mount gets
`Busy`. The model finds no INV2 trace for B. But "no commit between the fresh read and the deletes"
is weaker than "no live intent for a sealed generation", which is what `intents-ended` and delete
safety mean.

**Place-less race / key scope.** The checked-in round-28 text is A4 and is **not closed**: a
place-less registration reads the seal absent, the seal transaction commits its empty read, then the
registration commits (INV2) — the reviewer's race. Kind-5 fixes it only if it is
`hash(catalog, sandbox)`: `mount_place` can name the Sandbox while `machine` is NULL when the record
is unreadable (`record/sandbox.rs:713-717`), so the registration that must be blocked cannot form
B's `(machine,sandbox)` key (B-null). The seal lookup already matches by name when machine is NULL;
the lock must too.

## SQLite and crash
No session keys. A home `.reconcile/seal.lock` `flock` is invisible to the Store registration
(daemon/worker process; another container on docker). SQLite's single writer serializes the seal
transaction with the registration, closing A; it does not cover B's phase/deletes (home/worker steps
outside the transaction), so a registration commits between the read and the phase (B-sqlite).
Holding the write transaction across the section would block every Store write and still not make
the home phase atomic. On a kill the flock is released and a later scan redoes the read, but a
registration in the gap is unguarded; A's committed seal survives (otherwise no phase was written
and the scan redoes). After a crash B's phase can sit beside a registration (INV3); A can trust the
seal, B cannot. **B is not implementable with the same closure on both backends.**

## Cost
| | A (table) | B (lock only) |
|---|---|---|
| schema | 1 table, 6 columns | none |
| SQLite | `add_gc_seal` step, expected-table entry, DDL fragment, config insert, migration test | `.reconcile/seal.lock` lifecycle (does not cover the Store) |
| PostgreSQL | `SCHEMA_VERSION` 4→5, `TABLES` 27→28, `POSTGRESQL_LATEST`/`POSTGRESQL_PHASES`/`format_of`, `POSTGRES_SCHEMA_4` + `OUTDATED`/`upgradable_store`/`From`, frozen v4 SQL (3 files) + `columns.txt`, v5 `columns.txt`, `V4_*`/`V5_*`, step 4→5 + chain, upgrade tests | none |
| Store code | statement map put/get, `insert.sql` `{sealed}` ($19/$20/$21), `register_in` read, kind-4 + name-only kind-5 | kind-5 on every named registration; a long-lived sweep Store session/lease; no `insert.sql` |
| semantics / hold | durable phase, sound skip path; short lock (one seal transaction) | phase untrusted, skip path removed, late registration leaks; lock held 30 s + `Forget`/`remove_dir_all` |

## Failure modes
- **Hung sweep:** B blocks every named mount of the Sandbox (incl. a re-created G+1) across the
  worker `Forget` and unbounded `remove_dir_all`; the 30 s watchdog cannot preempt D-state I/O. A's
  short seal transaction does not block the deletes, and the committed seal fails mounts fast.
- **Starvation / deadlock:** A's seal can refuse a place-less mount of a re-created name until the
  next retire (§36); B blocks only during the sweep, unboundedly if it hangs. A releases kind-5
  before `mount_intents::end`; B holds it across the section, so a sweep that later takes kind-2/4
  can deadlock with a mount holding one and waiting for kind-5.

## Plan deltas (B fails; nothing removed from A)
- **§6.5 "排序" (line 482):** add name-scoped **kind-5 = hash(catalog, sandbox)**, taken
  session-shared by every named registration on both paths (placed/place-less,
  `one_message`/`register_in`) before the seal read, xact-exclusive by `gc_seal_generation`. Keep
  kind-4 only as defense in depth (redundant once kind-5 covers every named registration).
- **§36 "模型对应":** list the new model; the round-28 text is A4 (open) until the kind-5 paragraph
  lands. Schema rollout (table, SQLite step, PG v4→v5) is unchanged.
- **§5.B step 3 / §6.4:** `place_less.count == 0` is final only because the name key serializes
  every named registration.
