# #814 GC-admission rollback — formal model **v5**

An explicit-state model of the design in
[`docs/issues/2.0-mine/814-analysis.md`](../814-analysis.md) (round 21).  v1 was
reviewed and found **unsound** (six findings); v2 rebuilt the transition system
under two profiles but was itself reviewed and found unsound in **four** places;
v3 fixed those four but was then reviewed and found to be a **relabel, not a
fix**, in three places.  v4 changed exactly those three; v5 adds the two fixes
the round-22 review requires (fix A and the `admit_ran` gate, below).  Every
change is recorded in [`CHANGES-v5.md`](CHANGES-v5.md) (one row per finding);
[`CHANGES-v4.md`](CHANGES-v4.md) keeps the earlier round.

The question the model asks is narrow and testable: **can a refused GC call's
own admission debt survive the refusal?**  The model explores every
statement-level interleaving of the refused call, a concurrent retry, the
failure-path sweep, a concurrent removal marker, an operator
`gc_mark_uncertain`, the callers' releases, and (where relevant) the store lane
and advisory keys.  It reports, per case and per obligation, the shortest
counterexample trace with the **actual committed state diff** of every step.

## Profiles

| Profile | Meaning |
|---|---|
| `plan` | the v5 design text (round 21 + fix A + `admit_ran`): a failure-path sweep in its own write transaction; PostgreSQL `SELECT … FOR UPDATE` scan of the conflict set, ordered by `op_id`; `settle_dead_tuple` (`DELETE … RETURNING op_id`, `IS`/`IS NOT DISTINCT FROM`, `state <> 'done' AND uncertain = 0` / `NOT uncertain`); the placement and keys §6.2 gives each call path |
| `tree` | the shipped tree: no failure-path sweep; `settle_dead` deletes through `release_in` (`DELETE … WHERE op_id = $1`) inside the refused transaction, so the rollback discards the adoption |

Every obligation below is reported under both profiles.  A `tree` verdict is
not a hypothetical: it is what the current code does.

## When the model calls the refused call finished

The state where the refused call's return is judged is **`returned`**:

```
returned = A aborted  AND  S finished (when the call has an admission: `admit_ran`)
           AND  REL committed (when the call pre-registered an intent)
```

B is a second-session retry and M is a different call (a concurrent
`gc_remove_branch` on Branch B ≠ K); neither is part of A's return, and a
marker that finishes after A cannot retroactively clean the state A returned
in.  I2 (and I7) are evaluated at `returned`.  `done` still requires every
caller that *started* (A, B, M, S) plus REL to be final; it is kept for
liveness and trace selection only, and no obligation is judged there.  This is
the v4 correction of v3's `done`: v3 waited for M, so 37/40 looked clean at a
state that is not the call's return.

## What the plan prescribes per call path

This is the model's reading of §6.2/§6.3, stated so a reviewer can check it:

| Call path | Plan config | Model scenario(s) |
|---|---|---|
| **registration** (`gc_register`: mount/init/merge) | sweep in `register_separately`, after `run_turn`/`provider.write` returns `Err` and **before** `session_unlock`, but only when `register_in` reached `settle_dead` (`admit_ran`); a `validate_scope` refusal does **not** sweep (the fix-A refusal; §6.2 item 3); PostgreSQL scan is the call's `(statement, params)` mapped to its `_locked` sibling (`FOR UPDATE`, `ORDER BY op_id`); the call's session keys are still held; `Mode::Admit` (no lane) for the sweep | `refusal`, `own_done` (no-row refusal), `removal_registration` (Branch-scope Removal intent), `branch_register_retired` (fix A refusal), `store_compact` (Store scope) |
| **mount registration** (`register_mount`, one message) | §6.2 item 3: never sweep this branch — the one-message attempt never deletes.  Its tx1 window (a mount is `Mode::Admit`) is modelled in `admit_window`, not as a sweep site | `admit_window` |
| **`branch.remove`** | wrap the whole marker transaction; run the sweep with the `(ALL_BRANCH, params)` `admit` ran, only after `admit_ran`; a pre-admission `branch::branch` `Missing(Branch)` does not sweep; own intent's keys stay held by the caller through marker + sweep | `branch_remove`, `branch_remove_prescan` (pre-scan passes, marker write refuses), `branch_remove_missing` (pre-admission Missing), retry 65–67 |
| **`project.delete`** (`delete_stack`) | wrap the whole marker transaction; `hold_project=false`, `ALL_PROJECT`; the scan pair fills an outer `Option` slot only after `stack_deleted_ms`/`layer_stack` succeed, and the sweep is handed **that** pair (`params![stack, Some(record.name), op]`), never a re-derivation from the call's intent (§6.2 item 2); the sweep runs only when `admit_ran` (the slot is the pair store, not the gate); an early `Retired`/`Absent` leaves both false | `delete_stack`, `delete_stack_early` |
| **`project.hide_path`** | wrap the whole marker transaction; the sweep runs only after `admit_ran`; a pre-admission `layer_stack` `Missing(LayerStack)` does not sweep; **keyless** sweep: its `lock_scope(2, stack, false)` is transaction-scoped, so no session key survives the rolled-back marker; the inline pair binds `intent.project`, which `project_removal` names; SQLite `remove_path` writes `path_removed` and then can refuse at `paths_advance_epoch` | `hide_path_epoch`, `hide_path_deadlock`, `hide_path_missing` (pre-admission Missing) |
| **`store.compact`** | a Store-scope registration through `register_separately` (`ALL_STORE`); the compaction's exclusive Store key is held | `store_compact` |

### The `hide_path` key: not required under the accepted deferral

v2 introduced two sweep-key configurations for `hide_path`
(`hide_path_keys=(("project","exclusive"),)` in 39 and `("shared")` in 40) and
called the exclusive one "the fix".  v3 then removed both I2s by waiting for M
and concluded that no key is needed.  That conclusion survives, but its premise
does not: M's marker write can refuse (`RETIRE_INSERT` 0 -> `Busy`, the same
write that refuses A in 51/52) or M can abort after settling, and then the dead
rows are not paid by anyone.  Under `returned`, **37 and 40 report I2** at the
call's return: the 40P01 sweep is a §8 item 3 deferral, and the plan accepts
that the dead rows stay for the next refused call.

So the answer is: **the plan does not need a `hide_path` key** — because it
accepts the deferral, not because M pays the debt.  39 (exclusive project key)
is the only variant where the sweep itself pays: the key serialises M behind
the sweep, the sweep commits its own adoption, and M starts after the call's
return with the rows already gone (18 states, no 40P01).  A shared key (40)
buys nothing for the event or the debt.  If the plan were changed to require
the call's own adoption at every return with no deferral, the exclusive project
key (or an equivalent serialisation) would be required; under §8 item 3 it is
not.  The dossier review ruled a `hide_path` session key out, and none is added
to the model or the plan.

## The `delete_stack` slot and the pair's `$2`

`all_project.sql`'s branch arm is

```
scope_kind = 'project' AND scope_id = $1
OR scope_kind = 'branch' AND (project = $2 OR scope_id IN (SELECT branch_id FROM branch WHERE layer_stack_id = $1))
```

so `$2` is load-bearing for one disjunct.  §6.2 item 2 has `delete_stack` fill
the slot with `Some(record.name)`; a *re-derivation* from the call's own intent
binds `intent.project`, and the shipped `project_removal_from_id` intent records
no project name — `$2` NULL makes `project = $2` never match, and the scan
narrows to the `branch` subquery.  The model carries that pair
(`model.sweep_pair_named`, `scan_rows(..., named=...)`) and distinguishes the
one row only the named pair reaches: a Branch-scope intent whose `branch` row is
gone (`scope="branch-detached"`).

The new **I9 pair obligation** says the sweep's scan must be the admission's
pair: no `admit_ran` means there is no pair, so a scan there is a violation,
and a `rederived` pair against an admission is a violation.  I5 is the gate
(the sweep may run only after `admit_ran`); I9 is the pair rule, and neither is
the other.  The matrix now pins: 41 (slot pair: op 23 is judged and adopted,
I9 holds), 42 (re-derived pair on PostgreSQL: op 23 is silently dropped; I2(c)
is vacuous because the pre-scan refused before any settle, but **I9 fires**),
43 (re-derived pair on SQLite: tx1 settled op 23, so I2(c) catches the narrowed
sweep **and I9 fires**), 24 (early `Retired` with no admission and a re-derived
sweep: I5 and I9 fire), and 62/64 (a pre-admission `Missing(Branch)` /
`Missing(LayerStack)` with "sweep on any `Err`": I5 and I9 fire).

Fix A (v5) makes the detached row writer-unreachable: the only production
Branch-scope registration is `branch.remove`, and a Branch/stack retired
between its name read and `register_in` now refuses.  The op-23 fixtures stay
as the pair-rule witness: they are reachable only in the validation mutant
(case 60), which is exactly the row the old lemma allowed.

### The detached-Branch premise: fixed, not assumed

The v4 model kept the detached row synthetic and called the lemma an
**unverified obligation** on the implementation.  v5 removes that: the row was
writer-reachable (the `branch.remove` read → register race, §6.2.6), and fix A
closes it in `register_in`:

> `register_in` validates a Branch-scope intent before `settle_dead`: the
> filtered `branch::branch` lookup and its `layer_stack` must be live, or the
> call refuses `Missing(Branch)`/`Missing(LayerStack)`.  The registration holds
> the project key shared (Branch key exclusive), while `project.delete` takes
> the project key exclusively for its registration and marker, so the two
> cannot interleave between the validation and the insert.  A crashed intent is
> visible through `all_project`'s Branch subquery until the Branch row is gone,
> so `project.delete`'s own registration settles it (dead), refuses it (live)
> or reports `Unresolved` before the marker.  Only compaction removes
> `branch` rows; its Store-exclusive key excludes a live Branch-scope intent
> and its own `all_store` registration settles a dead one.  `gc_intent` has no
> FK to `branch`, so this is a code invariant, not a schema one.

The model states it as **I10**: case 59's registration refuses and leaves no
intent; case 60 skips the validation and inserts the detached row, which I10
rejects.  The old detached fixtures (23/24/41–43) are writer-unreachable under
fix A and are kept as the pair-rule/mutant witness.  The §6.3 item 11 store
tests (`11/branch_register_refused_*`, `11/name_reuse_detached_pg`) are the
real-store witness; there is **no remaining unverified detached-row
obligation** in the design, though the FK gap means the invariant is enforced
by `register_in` and the key ordering, not by PostgreSQL.

A second v5 obligation is the **`admit_ran` gate** (I5): the sweep runs only
for a refusal whose admission ran.  It is not I9; I9 says which pair the sweep
must scan, and §6.2 item 2's "sweep on any `Err`" was the v4 shape that let a
pre-admission `Missing(Branch)`/`Missing(LayerStack)` run with no pair at all.
The sweep's own protection is the `FOR UPDATE` locking scan and the tuple
(cases 65–67); the own-intent keys are held where they exist, but are not the
gate.

## Files

| Path | Role |
|---|---|
| `model.py` | row/lock/key/lane state, guarded actions, transactional write sets, `40P01` victim abort |
| `check.py` | BFS with dedupe, the obligation checks at every state, shortest trace + actual state diff, trace writer, label audit |
| `mapping.md` | action → code map: **shipped** vs **new** (plan target); per-call-path config; what is not modelled |
| `CHANGES-v4.md` | one row per v4 reviewer finding: v3 defect, v4 fix, evidence; the dossier lemma text |
| `CHANGES-v5.md` | one row per v5 finding: the writer-reachable detached row and the `admit_ran` gate; fix A choice and caller audit |
| `CHANGES-v2.md`, `CHANGES-v3.md` | the earlier review rounds, kept for history |
| `traces/` | one generated file per case/verdict: configuration, shortest trace with actual state diffs, final state, proposed Rust test skeleton |
| `README.md` | this file |

## Run

```bash
cd docs/issues/2.0-mine/formal/814
python3 check.py --all                     # the reproduction matrix (68 cases)
python3 check.py --all --write-traces      # regenerate traces/
python3 check.py --all --audit-labels      # no emitted action lacks a code mapping
python3 check.py --case 37_hide_path_deadlock_keyless_sweep_victim
python3 check.py --list
```

`--all` exits non-zero if any case stops matching its expected verdict.  No
dependencies beyond the Python standard library.

## Toolchain decision (recorded, as required)

Checked in the LayerFS sandbox before v1 was written, and unchanged:

```
command -v java          -> not found
ls /usr/lib/jvm          -> absent
find / -name 'tla2tools*.jar' -> none
command -v tlc           -> not found
python3 -V               -> Python 3.11.2
```

There is no JDK and no TLA+ distribution in the sandbox, so TLA+/TLC is not
usable without installing a JDK into the Workspace — an environment change the
task does not ask for.  The task's stated fallback applies: an explicit-state
checker in Python, which is equivalent at this size.  The largest single case
has **199 reachable states** (no cap is used to justify termination; the
`MAX_STATES=400_000` guard is never approached).

## State space

Exact BFS counts, no cap, no partial-order reduction.  Every reported state is
reachable and every transition is generated.  `--all` runs **68 independent
configurations**; totals sum the per-configuration searches.

| # | case | profile | states | trans | depth | result |
|---|---|---|---:|---:|---:|---|
| 01 | admitted mount opid window | tree | 43 | 63 | 11 | I1 |
| 01b | admitted mount opid window plan | plan | 48 | 68 | 14 | I1 |
| 02 | control admitted sqlite serialises | tree | 21 | 20 | 11 | holds |
| 03 | registration plan | plan | 32 | 34 | 14 | holds |
| 04 | registration tree | tree | 8 | 7 | 7 | I2 |
| 05 | registration plan sqlite | plan | 21 | 21 | 11 | holds |
| 06 | registration tree sqlite | tree | 8 | 7 | 7 | I2 |
| 07 | tuple eq null | plan | 24 | 30 | 11 | I2 |
| 08 | no flags same ms mark | plan | 92 | 139 | 13 | I3 |
| 09 | flags same ms mark | plan | 98 | 123 | 15 | holds |
| 10 | same ms retry no lock | plan | 147 | 264 | 16 | I1+I3 |
| 11 | same ms retry locked | plan | 199 | 329 | 19 | holds |
| 12 | new owner retry no lock | plan | 147 | 264 | 16 | holds |
| 13 | sweep op id applier | plan | 147 | 264 | 16 | I1 |
| 14 | no returning | plan | 32 | 34 | 14 | I8 |
| 15 | sweep on success | plan | 45 | 58 | 12 | I5 |
| 16 | sweep takes lane | plan | 32 | 34 | 14 | I6 |
| 17 | sweep busy | plan | 32 | 34 | 14 | I2 |
| 18 | sweep busy leaked | plan | 32 | 34 | 14 | I2+I7 |
| 19 | sweep unknown | plan | 32 | 34 | 14 | I2 |
| 20 | own row done plan | plan | 12 | 11 | 11 | holds |
| 21 | own row done tree | tree | 6 | 5 | 5 | I2 |
| 22 | bown settle | plan | 50 | 78 | 15 | holds |
| 23 | delete stack slot early | plan | 2 | 1 | 1 | holds (slot None) |
| 24 | delete stack rederive | plan | 14 | 19 | 7 | I5+I9 (slot None; narrowed scan) |
| 25 | branch remove plan sqlite | plan | 12 | 11 | 11 | holds |
| 26 | branch remove tree sqlite | tree | 8 | 7 | 7 | I2 |
| 27 | branch remove plan pg | plan | 13 | 12 | 12 | holds |
| 28 | branch remove tree pg | tree | 6 | 5 | 5 | holds (vacuous I2) |
| 29 | branch remove release leak | plan | 10 | 9 | 9 | I2 |
| 30 | delete stack plan sqlite | plan | 12 | 11 | 11 | holds |
| 31 | delete stack tree sqlite | tree | 8 | 7 | 7 | I2 |
| 32 | delete stack plan pg | plan | 13 | 12 | 12 | holds |
| 33 | delete stack tree pg | tree | 6 | 5 | 5 | holds (vacuous I2) |
| 34 | hide path epoch plan | plan | 11 | 10 | 10 | holds |
| 35 | hide path epoch tree | tree | 7 | 6 | 6 | I2 |
| 36 | hide path epoch marker leak | plan | 11 | 10 | 10 | I2 |
| 37 | hide path deadlock keyless sweep victim | plan | 83 | 102 | 17 | 40P01+I2 (deferral) |
| 38 | hide path deadlock keyless marker victim | plan | 60 | 75 | 17 | 40P01, no I2 |
| 39 | hide path deadlock keyed | plan | 18 | 17 | 15 | holds (keyed; sweep pays) |
| 40 | hide path deadlock shared key | plan | 83 | 102 | 17 | 40P01+I2 (deferral) |
| 41 | delete stack slot named | plan | 15 | 14 | 14 | holds |
| 42 | delete stack rederive pg | plan | 13 | 12 | 12 | I9 (pair rederived; vacuous I2(c)) |
| 43 | delete stack rederive sqlite | plan | 13 | 12 | 12 | I2+I9 |
| 44 | removal registration plan pg | plan | 14 | 13 | 13 | holds |
| 45 | removal registration tree pg | tree | 7 | 6 | 6 | I2 |
| 46 | removal registration plan sqlite | plan | 11 | 10 | 10 | holds |
| 47 | removal registration tree sqlite | tree | 7 | 6 | 6 | I2 |
| 48 | store compact plan | plan | 13 | 12 | 12 | holds |
| 49 | store compact tree | tree | 6 | 5 | 5 | I2 |
| 50 | hide path deadlock tree | tree | 9 | 8 | 8 | holds |
| 51 | branch remove prescan plan pg | plan | 16 | 15 | 15 | holds |
| 52 | branch remove prescan tree pg | tree | 10 | 9 | 9 | I2 |
| 53 | b settles keep live | plan | 60 | 104 | 14 | holds |
| 54 | b settles keep uncertain | plan | 136 | 246 | 17 | holds |
| 55 | b settles no row refusal | plan | 36 | 60 | 10 | holds |
| 56 | hide path marker prescan refuse | plan | 25 | 34 | 14 | holds |
| 57 | hide path unlocked sweep gone | plan | 40 | 50 | 13 | holds |
| 58 | branch remove rel none | plan | 12 | 11 | 11 | holds |
| 59 | branch register retired plan | plan | 3 | 2 | 2 | holds |
| 60 | branch register retired mutant | plan | 8 | 7 | 7 | I10 |
| 61 | branch remove missing plan | plan | 4 | 3 | 3 | holds |
| 62 | branch remove missing mutant | plan | 17 | 18 | 7 | I5+I9 |
| 63 | hide path missing plan | plan | 2 | 1 | 1 | holds |
| 64 | hide path missing mutant | plan | 10 | 10 | 5 | I5+I9 |
| 65 | branch remove retry kept | plan | 76 | 108 | 17 | holds |
| 66 | branch remove retry opid mutant | plan | 65 | 89 | 14 | I1 |
| 67 | branch remove retry tuple nolock | plan | 65 | 89 | 14 | holds |
| | **total / maximum** | | **2378** | **3330** | **19** | **68/68 expectations met** |

The matrix sums independent searches; a single configuration's state space is
at most 199 states, so each search is exact and exhaustive.

## Obligations

Checked at **every** state.  Transition-level violations are raised by the
committing action; state-level ones by `check.py`.

* **I1 — no live-row deletion.**  A committed observer delete (`release_in`
  from `settle_dead`, `settle_dead_tuple`, or a retry's own `release_in`) must
  not remove a row whose operation is actually live (`Row.live`).  The owner's
  own release (`del_own`) is exempt.  Violated by the shipped tx1 window
  (01/01b) and by the `op_id`-applier mutant (13); the specified plan does not
  close tx1 (§8 item 10).
* **I2 — a refusal leaves no residue and persists its own adoption.**  At the
  call's return (`returned`, i.e. A aborted, the sweep final when the call has
  an admission pair, and REL committed when it pre-registered an intent):
  * (a) no row for the call's own `op_id` (a retained `done` audit row is not
    an intent);
  * (b) no `branch_retired` / `layer_stack_retired` / `path_removed` marker,
    no `project_epoch` bump and no `kept_node` attributed to the call;
  * (c) **per-call progress**: every row the call itself set out to settle is
    gone or at a different `version`.  The set is tx1's `settle_dead` set plus,
    when the plan's sweep exists, the sweep's candidate set (the rows its scan
    locked/was handed).  A sweep that aborts before its delete still owes
    them.  **This is checked even after `40P01`** — v1 skipped it exactly
    there.

  I2(c)'s set is the sweep's own scan where tx1 settled nothing, so a *narrowed*
  sweep is invisible to it in exactly that shape: 42 (PG pre-scan refusal) and
  24 (no admission) show it, 43 shows the obligation catching the same mutant
  where tx1 did settle the row.  v3 stated the limit; v4 added **I9** so a
  narrowed/re-derived scan is a violation in its own right, not only through
  I2(c); v5 makes the no-admission shape explicit with `admit_ran` (I5) and
  cases 62/64.
* **I3 — the tuple guard is sound.**  A sweep delete that makes a tuple claim
  may remove a row only if its `version` equals the judged snapshot's.  An
  `op_id`-only applier makes no tuple claim (13 is I1, not I3).  The same-ms
  retry without the lock (10) and the no-flags mark (08) fail.
* **I4 — RETIRED.**  v1's "from every `40P01` state a clean state is
  reachable" was an existential over schedules; one cycle partner completing
  the deletes made it true.  v4 keeps it retired and asserts no such property.
  What v4 *does* show is per-call: 37/40 return at the abort with the judged
  rows still there, so I2 is the **§8 item 3 deferral** — a `40P01` sweep
  defers its own adoption to the next refused call.  The `__RECOVERS` traces
  still show the M-commit schedule where M finishes the deletes, but the model
  no longer relies on it: `M:marker-refuse` and `M:abort` are in the relation,
  and the call's I2 is already decided before M finishes.
* **I5 — the sweep runs only after the admission ran (`admit_ran`).**  An
  admitted call must not sweep; a removal wrapper's pre-admission
  `Missing(Branch)`/`Missing(LayerStack)` and `delete_stack`'s early
  `Retired`/`Absent` leave `admit_ran` false, so there is no pair and no sweep.
  The flag is set when the pre-admission reads pass and the pair is known (the
  `delete_stack` slot is the pair store, not the gate); the registration sweep
  is gated the same way on a `validate_scope` refusal.  Mutants 15, 24, 62, 64.
* **I6 — the failure-path sweep takes no lane.**  It is `Mode::Admit` and
  writes only `gc_intent`; it must not acquire `store_lane`.  Mutant 16.
* **I7 — the caller gets the original refusal.**  A sweep `Busy`/`40P01`
  (row-lock timeout or deadlock) is a deferral: the call reports its original
  `MountsActive`/`BusyOp`/`Unresolved`/`Conflict`.  Only a sweep
  `Unknown`/`Stale` escalates the reply to `Unknown`.  Mutant 18 leaks `Busy`.
* **I8 — the released count is the tuple applier's row count.**  The sweep's
  `released` is the sum of `settle_dead_tuple`'s returned rows; a `DELETE`
  without `RETURNING op_id` deletes correctly but reports zero.  Mutant 14.
* **I9 — the sweep's scan is the admission's pair.**  The sweep must scan with
  the `(statement, params)` the call's `admit` ran.  `admit_ran` false means
  there is no pair at all, so any scan is a violation; a re-derived pair (NULL
  `$2`) is the §6.2 item 2 mutant.  I9 is the **pair rule**, not the gate
  (I5).  Violated by 24 (no admission), 42 (PG re-derived), 43 (SQLite
  re-derived), 62 and 64 (a sweep on a pre-admission `Missing`).  The
  detached-row fixture is writer-unreachable under fix A (see the lemma
  section); cases 41–43 keep it as the pair/mutant witness.
* **I10 — a Branch-scope intent is registered only with a live Branch and
  stack.**  `register_in` refuses before `settle_dead` when the filtered
  `branch::branch` lookup or its `layer_stack` is not live (fix A).  Case 59
  refuses and leaves no row; case 60 skips the validation and inserts the
  detached row, which I10 rejects.  This is the code invariant that closes the
  §6.2.6 race; `gc_intent` has no FK to `branch`, so §6.3 item 11's store
  fixtures are the real-store witness.

## Verdicts, plan vs tree

| Obligation | `plan` | `tree` |
|---|---|---|
| I1 | **VIOLATED** by the pre-existing admitted tx1 window (01b) and by the sweep-op_id (13) / no-lock same-ms (10) mutants.  The specified sweep itself does not delete a live row. | **VIOLATED** by the same admitted window (01); the tree has no tuple sweep. |
| I2 | **VIOLATED by the listed mutants and by the two §8 item 3 deferrals**: 07, 17, 18, 19, 29, 36, 37, 40, 43.  **37/40 now report I2** at `returned` (A aborted, S `busy`, M still active); 38 (marker victim) holds, 39 (keyed) holds, 41/51/53–58 hold.  42 violates **I9** (the narrowed sweep is caught by the pair obligation); 24 violates I5+I9. | **VIOLATED** on every refused registration / removal where tx1 adopted: 04, 06, 21, 26, 31, 35, 45, 47, 49, 52.  The PG marker cases 28/33 are vacuous (the pre-scan refuses before any delete); 52 is the PG loss on a pre-scan that *passed*. |
| I3 | **VIOLATED** by the no-lock same-ms retry (10) and the no-flags mark (08); holds in the specified design (09, 11). | n/a — no tuple sweep. |
| I4 | **RETIRED**; non-guarantee recorded. | **RETIRED**. |
| I5 | **VIOLATED** by sweep mutant 15 and by the no-admission shapes (24, 62, 64; 24/62/64 also violate I9); holds in the design (23, 41, 61, 63, 65–67). | n/a — no sweep. |
| I6 | **VIOLATED** by mutant 16; holds in the design. | n/a. |
| I7 | **VIOLATED** by mutant 18; holds on every real deferral (17, 19, 37, 38, 40). | n/a. |
| I8 | **VIOLATED** by mutant 14; holds in the design. | n/a. |
| I9 | **VIOLATED** by 24 (no admission), 42 (PG re-derived), 43 (SQLite re-derived), 62 and 64 (sweep on a pre-admission `Missing`); holds in the design (41) and every admission-pair case.  The detached row is now writer-unreachable under fix A; the pair rule stays as defense-in-depth. | n/a — no sweep. |
| I10 | **HOLDS** in the design (59); **VIOLATED** by the validation mutant (60), which registers the detached row.  The shipped `tree` has no validation yet, so the mutant is the plan's counterexample. | **VIOLATED** in the shipped tree's shape (no `validate_scope`); the v5 plan fixes it. |

## Reproduction table

| Required finding | Case | Obligation | Realizable? |
|---|---|---|---|
| (a) retry UPSERT between scan and delete, admitted path | 01 / 01b | I1 | **yes** — a mount is `Mode::Admit` (no lane), an Init retry is `Mode::Write`; the shared project key is compatible.  SQLite control 02 holds. |
| (b) `NULL evidence` breaks `col = $n` | 07 | I2 | **yes** — a `PlaceAuthority::default()` mount records no place tokens |
| (c) `updated_ms` / same-ms byte-identical retry | 10 | I1 + I3 | **yes, not deterministically schedulable** — `insert.sql` binds `now_ms()` and rewrites the rest from the same intent, so same process + same millisecond is byte-identical (plan §4.1); only a test's clock pin is hard.  The lock (11) closes it; 12 shows a real new-owner retry changes the tuple and needs no lock. |
| (c′) flags guard `state <> 'done' AND uncertain = 0` | 08 / 09 | I3 | **yes** (synthetic same-ms row) |
| (d) deadlock between the sweep and a removal marker | 37 / 38 / 40 / 39 | **I2 deferral** (37/40); 38 holds; 39 keyed | **yes** — the plan's keyless `hide_path` sweep.  At `returned` 37/40 still hold rows 20/21, so I2 is the §8 item 3 deferral.  M's marker can refuse or abort after settling (same `RETIRE_INSERT` 0 as 51/52), so "M finishes the deletes" is no longer assumed.  39 is the only variant where the sweep itself pays. |
| (e) the marker fails after settling (v4 finding 2) | 37 / 40 / 39 | I2 (deferral) | **yes** — `M:marker-refuse` / `M:abort` are in the relation; with either, the done state still has rows 20/21 and I2 (one state each in a dedicated run). |
| (f) the detached-Branch premise (v4 finding 3) | 41 / 42 / 43 / 24 / 59 / 60 | I9 / I10 | **fixed** — the old fixture is writer-unreachable under fix A; 59 refuses, 60 (no validation) creates the row and I10 fires. |
| (g) the writer-reachable registration race (v5 finding 1) | 59 / 60 | I10 | **yes** — retire the stack, then register; with fix A `Missing(Branch)`, without it the detached row. |
| (h) the sweep gate on a pre-admission error (v5 finding 2) | 61–64 | I5 / I9 | **yes** — `branch::branch` and `layer_stack` refusals before `admit`. |
| (i) a retry reappearing after the scan (v5 finding 2) | 65–67 | I1 / tuple | **yes** — the `FOR UPDATE` lock re-reads it; the tuple CAS keeps it; the `op_id` mutant deletes it. |
| the shipped defect itself | 04 / 06 / 21 / 26 / 31 / 35 / 45 / 47 / 49 / 52 | I2 | **yes** — the current tree |
| the PG-permanent path | 44 / 45 | I2 | **yes** — `gc_register(&branch_removal_intent)`, not `gc_remove_branch` (whose pre-scan refuses first) |
| the PG pre-scan can *pass* (v3 finding 3) | 51 / 52 | — / I2 | **yes** — dead rows only, then the marker write refuses (`RETIRE_INSERT` 0 → `Busy`) |
| the `delete_stack` slot and the `$2` pair (v3 finding 2 / v4 finding 3) | 23 / 24 / 41 / 42 / 43 | I5 / I9 / I2 | **yes (fixture)** — the `$2`-only row is writer-unreachable under fix A; I9 is the pair rule and 60 is the mutant that creates it |
| the seven unexercised actions (v3 finding 4) | 53–58 | — | **yes** — B:keep/refuse, B:no-row-refusal, M:prescan-refuse, S:gone, REL:none |
| design as specified | 03, 05, 09, 11, 12, 20, 22, 23, 25, 27, 30, 32, 34, 39, 44, 46, 48, 50, 51, 53–59, 61, 63, 65, 67 | — | design target |

## New findings in v4 (kept for history; finding 3 is superseded by v5)

1. **`done` is not the call's return.**  v3 made `done` wait for every started
   caller, including the concurrent marker M, and judged I2 there.  M is a
   different call (a concurrent `gc_remove_branch` on Branch B ≠ K), and B is a
   second-session retry; neither is part of the refused call's return.  In 37
   the state where A has aborted and S has finished is the real return, and
   rows 20/21 are still there.  v4 judges I2 at `returned = A aborted ∧ S
   finished ∧ REL`; `done` is liveness only.  37/40 are the §8 item 3
   deferral, 38 is unchanged, 39 is the keyed variant where the sweep pays.
2. **The keyless `hide_path` sweep is not saved by M.**  v3's "no key needed"
   rested on M's marker committing the victim's deletes.  M's marker is the
   same `RETIRE_INSERT` that refuses A in 51/52, and a crash after M's settle
   rolls the deletes back too.  With `M:marker-refuse` or `M:abort`, a done
   state still has rows 20/21 and I2.  The conclusion (the plan does not need a
   `hide_path` key) survives **only because §8 item 3 accepts the 40P01
   deferral**, not because M pays; 39's exclusive project key is the only
   variant where the sweep itself pays.
3. **The pair rule had no witness on PostgreSQL.**  The detached-Branch row is
   the only row where the named `project = $2` arm differs from a re-derived
   NULL pair, and 42 (PG) released only op 1, so I2(c) was vacuous.  v4 adds
   **I9** ("the sweep's scan is the slot's pair"), which 42 and 24 now violate;
   and states the detached-Branch lemma (a `branch` row disappears only with
   compaction's stack-wide delete, or with a GC prune that retains a Branch
   named by a live intent while its stack is live -- in a retired stack
   compaction's Store-exclusive key is the exclusion; the project-exclusive key
   is transaction-scoped and I9 protects the sweep).  `gc_intent` has no FK to
   `branch`, so the lemma is an **unverified obligation** on the implementation,
   not a model theorem; the two §6.3 item 11 tests must assert it.

## New findings in v5

1. **HIGH — the detached row was writer-reachable on PostgreSQL.**  v4's lemma
   assumed no shipped Branch-delete path removes a Branch named by a live
   Branch-scope intent; it missed the `branch.remove` read → register race
   (§6.2.6).  A concurrent `project.delete` retires the stack between the read
   and `register_in`; the filtered lookup then makes the marker return
   `Missing(Branch)`, a crash leaves the intent, and compaction deletes the
   `branch` row while only compaction-kind intents are cleaned up.  A
   same-name new project's refused `delete_stack` reaches the dead intent only
   through `project = $2`.  Fix A: `register_in`'s Branch-scope
   `validate_scope`.  Cases 59 (refusal, no row) and 60 (no validation,
   detached row → I10).  No shipped caller breaks (the audit is in
   `CHANGES-v5.md`).
2. **MED — I9 was not the sweep's gate.**  I9 is a pair-provenance rule; the
   early `Retired`/`Absent` slot `None` covers `delete_stack` only.
   `remove_branch`'s `Missing(Branch)` and `remove_path`'s
   `Missing(LayerStack)` happen before `admit` and have no slot, so "sweep on
   any `Err`" runs without a pair.  Fix: `admit_ran` in every removal wrapper,
   and the same gate for a registration `validate_scope` refusal; the sweep's
   protection is the `FOR UPDATE` scan and the tuple, plus the own-intent keys
   where held.  Cases 61–64 (I5/I9) and 65–67 (the lock/tuple keep a retry).
3. **No unverified detached-row obligation remains.**  I10 is the code-shape
   obligation; the `gc_intent`-to-`branch` FK gap is recorded, and §6.3 item
   11's store fixtures are the real-store witness.  37/40 remain the §8 item 3
   I2 deferral; 42/43/24/62/64 violate I9 by design of the mutants.

## v3 verdicts that changed, and why

| v3 | v4 | Why |
|---|---|---|
| 37 "40P01, no I2" | 37 "40P01 + I2 (deferral)" | I2 at `returned`; M is a different call, still active |
| 40 "40P01, no I2" | 40 "40P01 + I2 (deferral)" | same; a shared key buys nothing |
| 39 "sensitivity" | 39 "keyed; sweep pays" | same verdict; now the only variant where the sweep pays on a 40P01 |
| 42 "holds (vacuous I2(c))" | 42 "I9" | the pair obligation sees the re-derived pair |
| 24 "I5" | 24 "I5 + I9" | the slot is `None` and the sweep scanned anyway |
| 43 "I2" | 43 "I2 + I9" | I2(c) plus the pair obligation |
| 10/11/12/13 "163/219/163/163" | 147/199/147/147 | `returned` releases A's session keys at the call's return, not at `done` (verdicts unchanged) |
| 53 "64 states" | 60 states | same release point; verdict unchanged |

## v4 → v5 verdicts that changed, and why

| v4 | v5 | Why |
|---|---|---|
| detached row "synthetic; lemma assumed" | **writer-reachable**; fix A refuses the registration | the `branch.remove` read → register race (§6.2.6) |
| 41 "holds; op 23 pair" | 41 still holds; 59 refuses, 60 **I10** | fix A moves the witness from the pair-only fixture to the registration refusal |
| 24 "I5 + I9" | 24 "I5 + I9" (no admission, not "slot None") | the gate is `admit_ran`, not the slot |
| — | 61/63 hold; 62/64 **I5 + I9** | pre-admission `Missing` shapes the v4 model could not express |
| — | 65/67 hold; 66 **I1** | a retry after the scan is kept by the lock + tuple, not by I9 |
| 44–47 "13/6/10/6" | 14/7/11/7 | the `validate_scope` step in the Branch-scope registration cases |
| totals 59 / 2 124 / 2 999 | **68 / 2 378 / 3 330** | new cases 59–67 |

## Abstraction and bounds (stated, not hidden)

* **Liveness is a per-scenario fact.**  `Row.dead` / `Row.live` encode the
  outcome of `OwnerView::owner_dead` and `PlaceView::settleable`; the model
  does not re-derive PID-namespace, boot-id or place logic.  This is safe for
  the question asked (interleaving of deletes and rewrites): every path
  branches on the same `settleable` predicate the code calls.
* **One project, one Branch, one sibling Branch, one detached Branch.**  Scope
  predicates reduce to the `ops_*` / `all_*` kind filter, the `*_branch` filter
  and — since v3 — the `project = $2` arm (`named=True/False`).  A detached row
  (Branch-scope, `branch` row gone) is the only row the two param sets disagree
  on; multi-project/branch stores are not modelled.  Under fix A the detached
  row is **writer-unreachable** (case 59); `branch_live`/`stack_live` are
  scenario facts and `validate_branch=False` is the mutant that reaches the
  row (case 60).  The model has no `branch` table and `gc_intent` has no FK to
  `branch`, so I10 is a code-shape obligation, not a schema theorem.
* **`admit_ran` is state; the `delete_stack` slot is the pair store.**  `Tx.admit_ran`
  is false until the pre-admission reads pass and the pair is known; `Tx.slot`
  is `None` before the stack record exists and `Some` once that pair can be
  built; `Tx.pair` records which pair the sweep scanned with (`slot` /
  `rederived`).  The slot is no longer the gate (v5).
* **Advisory keys are one shared/exclusive key per scope**, acquired in one
  atomic step with the lane; no key/lane ordering cycles.  Key *deadlocks* are
  not modelled; key *serialisation* is (39/40).
* **The lane is one exclusive resource.**  `Mode::Admit` never takes it;
  `Mode::Write` does.  A sweep that wrongly takes it is I6; lane timeouts are
  not modelled.
* **Row locks are tuple locks.**  A `SELECT … FOR UPDATE`, a `DELETE` and an
  UPSERT serialize on the row.  Predicate/index locks, gap locks and lock
  upgrades (other than the one `epoch_hold` comment describes) are not
  modelled.
* **Fields the guards never read** (`workspace`, `sandbox`, `machine`, `phase`,
  `generation`, `artifact`, `high_water`) are omitted.  `insert.sql` rewrites
  them, but the tuple CAS and the flags guard do not compare them.
* **Absent on purpose:** `mark_for_compaction` (SQLite; its transaction is
  aborted for a `none` decision, not a refusal — §6.1/§8.9); `#776` lost
  `COMMIT` replies; crash windows; options B/C/D/E; `store.repair_mount_holders`
  and other operator surfaces; foreign-boot / foreign-namespace rows
  (permanently unsettleable by design); the two-sweeps concurrency of §6.3
  8(a); the `hold_project` observability test (a one-session refusal is
  identical with either value, §6.3 item 11); the exact SQL texts (pinned in
  §6.3, not proven by this model); and a real PostgreSQL server.
* **State bounds.**  At most 4 rows in the `delete_stack` fixture, 4 in the
  deadlock fixture, 7 transactions, row versions 0–2, one lane, at most four
  advisory keys.  The largest search is 199 states; no bound is used to justify
  termination.  What the bounds exclude: longer retry chains, two concurrent
  sweeps, two removals on different Branches of one project, and any
  interleaving that needs more than one concurrent marker/retry.

## Actions the model exercises

`check.py --all --audit-labels` fails on any emitted action with no code
mapping (no phantom anchors) **and** lists the mappings no listed case drives.
v3 drove all seven actions v2 left undriven; v4 added `M:abort` and
`M:marker-refuse`; v5 adds `A:validate`, `A:validate-ok`,
`A:validate-refuse`, `A:lookup-refuse` and `A:precheck-refuse`.  The audit
reports **78** distinct emitted actions and no unexercised mapping.

## Reading a trace

Each `traces/<case>__<verdict>.md` file gives the configuration, the verdict
sought, the shortest action sequence, the mapped function for each action, the
**actual committed state diff** of every step (row adds/drops/changes, deleted
log, keys, lane, row locks, flags, the transaction `pc`/`status`/`stage`/
`judged`/`released`/`slot`/`pair`/`error`, and whether `done` flips), the final
state, and the obligations that state violates.  `check.py` verifies every
rendered step against the explored successor relation before writing the file.

Five verdict suffixes are written:

| Suffix | Target state |
|---|---|
| `__I1` … `__I9` | the first state violating that obligation |
| `__DEADLOCK` | the first `40P01` state.  At 37/40 this is the call's return (`returned=True`) even though `done` is false because M is still active; I2 is judged there.  At 38 the sweep is still active, so it is not yet the return. |
| `__RECOVERS` | the shortest path **from** the `40P01` state **to** the completed state, in one trace (the M-commit schedule where the concurrent caller finishes the victim's deletes) |
| `__HOLDS` | the shortest path to a completed (`done`) state — for the marker cases, to the state where the concurrent marker has also finished |
| `__COMPLETES` | a case that also renders the tail from its violation state to the completed state (used by 24, whose I5/I9 fire before the narrowed scan is visible) |
