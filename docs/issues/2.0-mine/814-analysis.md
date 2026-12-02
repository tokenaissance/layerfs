# #814 · GC admission: a refused registration rolls back its own dead-row adoption

> **Status:** analysis dossier. Read-only investigation; no production code, test or
> schema was changed. Baseline: this Branch head `1da06e6ba` — upstream `e397e570`
> plus the ported c2–c8 set (`9f09cbafb`); every `file:line` anchor below was
> re-verified read-only against that tree on 2026-12-01. `128fdd545` is not in this
> tree; the issue's `register_in` anchor (`admission.rs ~:532`) is
> `engine/crates/layerfs-persistence/src/gc/admission/intents.rs:522` here.
> Evidence tags: **[code]** read from source, **[tree]** verified present/absent in this
> tree, **[reported]** taken from the issue text and not reproducible here, **[open]**.

Executive summary:

* The mechanism in the issue is real: `settle_dead` deletes provably dead conflicting
  `gc_intent` rows inside the registration's own write transaction, and the refusal that
  follows makes that transaction roll back, so the deletions never reach the Store.
* The blast radius is wider than the issue states. On PostgreSQL the removal *marker*
  path (`branch.remove` / `project.delete` / `project.hide_path`) does **not even
  attempt** an adoption: its pre-scan refuses before `settle_dead` whenever one
  conflicting row is not settleable (`gc/admission/removal.rs:33-53`). The loss there is
  the removal's *own* intent registration (`history/branch_remove.rs:37-49`,
  `control/crates/layerfs-store/src/data/project/delete/run.rs:603`), which goes through the
  same `register_in`. A
  PostgreSQL Branch mount takes the one-message admission first
  (`gc/admission/mount.rs:57-143`), which never deletes a row and hands every refusal it
  cannot settle to that same statement-by-statement registration.
* SQLite runs the same code and loses adoptions the same way, but its only extra clearance
  is a different boot (`gc/admission/intents.rs:368-369`), which a local Store can prove
  dead: only a same-boot, same-PID-namespace row is a one-call delay. An `uncertain` row
  and a same-boot owner in another PID namespace are refused on **both** backends
  (the namespace check at `:375-377` is not gated on `shared_store`; only a place proof
  is, `place.rs:187`; an `uncertain` row at `place.rs:210-218`), so those are permanent on
  SQLite too. PostgreSQL's extra permanent cases are the other-boot row and the place
  proof it downgrades (`place.rs:187`).
* The documented last resort **is** shipped but is Branch-scoped: `store.repair_mount_holders`
  is the 13th `store` call (`api/crates/layerfs-api/src/families/store/mod.rs:28`), with
  `list`/`preview`/`settle`/`release`/`settle_legacy`/`audit`; it runs
  `gc_mark_uncertain`/`gc_release_done` with the same owner + place check admission uses
  (`control/crates/layerfs-store/src/admin/maintenance/repair_mount_holders.rs:192-241`)
  and `gc-runbook.md` §6 names it. It lists only Branch-scope Mount/Init/Merge/Removal and
  project-scope Init/Merge/Removal (`:192-214`) and needs a Branch name (`:138`), so a
  store-scope compaction row and a branch-less project are **not reachable** through it
  (unsupported, not merely manual). Dead foreign **compactions** that recorded their
  `gc_op` are cleared by `#776` (`resolve_lost_commit`/`settle_leftover`,
  `backend/postgresql/compact/cleanup.rs:118-151,246`); a compaction intent orphaned before
  its `gc_op` write (`run.rs:314` precedes Phase M) has no **dedicated** clearer: a provable
  orphan is adopted by the next registration's tx1 only if that registration commits
  (§3.3), and a foreign or uncertain one has **no shipped clearer at all** — neither the
  sweep nor the Branch-scoped operator call, which lists only Branch/project
  Mount/Init/Merge/Removal rows and needs a Branch name (`:192-214`, `:138`) and so can
  never name a store-scope compaction row; only the runbook-forbidden direct edit could
  clear it. For the mount/init/merge/removal kinds the operator call does exist, so there
  the missing piece is an **automatic** clear, not a surface.
* The chaos harness the issue cites (`engine/crates/layerfs-store-service/tests/chaos811.rs`,
  `tools/chaos811.py`) does not exist in this tree, so the 19/20-seed figure is an external
  observation. A deterministic two-row reproduction exists today (§1.4) and needs no chaos.
* Chosen option: **A — commit the adoptions, then refuse** (sweep on the failure path, own
  transaction, row-locked on PostgreSQL and tuple-guarded **for the sweep**; the admitted
  path's pre-existing `op_id` delete window is out of scope, §8 item 10). It is the only
  shape that also works for the SQLite `mark_for_compaction` call site, whose transaction
  is deliberately rolled back for a `none` outcome. See §6.

Document location note: the requested path is `docs/issues/2.0-mine/814-analysis.md`; the
tree's existing convention for this workstream is `core/docs/issues/project-41/`
(`gc-runbook.md`, `LayerFS-GC-spec.md`). This dossier follows the requested path.

## 1. 现象与复现

### 1.1 Reported symptom

`Ephemeral-AI-Lab/layerfs#814`, found by the `#811` V2 chaos runs: 3 hosts on one shared
PostgreSQL Store, 19 of 20 seeds. After a host dies with a `gc_intent` row behind, no host's
`store.compact` or `branch.remove` ever succeeds again, and the row set never shrinks. The
issue attributes it to the refusal rolling back the refused call's own dead-row adoption.

### 1.2 Harness status in this tree **[tree]**

* `engine/crates/layerfs-store-service/tests/chaos811.rs`: absent.
* `tools/chaos811.py`: absent.
* A recursive name search for `chaos` over the checkout (excluding `target/` and `.git/`)
  returns no file. The V2 harness cited by `#811` has not landed here.
* Consequence: the seed matrix cannot be re-run, and "19 of 20" stays **[reported]**.
  Acceptance in §6 must therefore be expressed as a deterministic test plus a *future*
  chaos run whose harness does not exist yet.

### 1.3 Deterministic reproduction (three steps, no chaos)

The deadlock is a property of two rows, not of timing. Nothing below needs a seed.

1. **Host A registers a mount** of Branch `B` on the shared Store. Row `RA`
   (`kind=mount`, `scope_kind=branch`, `owner_runtime=pid:<pA>@<sA>@ns:<nsA>`,
   `owner_boot=boot:<bootA>:ws:...`). Mounts only take *shared* keys, so this is allowed.
2. **Host B registers a mount** of the same Branch. Row `RB` with `ns:<nsB>`. Two mounts of
   one Branch are legal (`gc_intent_ops_*` excludes `mount`:
   `sql/sqlite/gc/intent_scope/ops_branch.sql:6`).
3. **Host A's process is killed and restarted in the same boot and PID namespace** (a
   `kill -9` of the daemon, not a container/machine restart; see §8.1 for why this
   distinction decides everything). From A's namespace the new process can prove `RA` dead
   (`pid:<pA>` no longer runs, `owner_boot` matches, `ns:<nsA>` matches); `RB` stays
   conservatively live (`ns:<nsB>` is another namespace).

Now every attempt by A to `branch.remove B` or `store.compact`:

* settles `RA` — `DELETE FROM gc_intent WHERE op_id=$1 AND state <> 'done' RETURNING op_id`
  (`sql/sqlite/gc/intent/release.sql:3`);
* refuses on `RB` — `classify` → `MountsActive` with one holder;
* rolls the transaction back — `RA` is back.

A's next attempt does exactly the same thing. `RA` is never cleared although A can prove it
dead, and `RB` can never be cleared by A at all.

On PostgreSQL this three-step story holds only once B's session is gone. A Branch removal's
intent takes the Branch key *exclusive* (`advisory_keys`, `gc/admission/intents.rs:584`), a
mount holds it *shared* (`sql/postgresql/gc/lock_session.sql`), and `register_separately`
takes the keys before it runs the admission (`intents.rs:958-962`). While B runs, A's
`branch.remove` is refused in `session_lock` — `session_lock_refusal` reports the intents at
that scope, so the dead `RA` and B's `RB` both come back as holders
(`gc/admission/advisory.rs:142-190`) — and `register_in` never runs: `settle_dead` deletes
nothing, and the adoption is not lost because it was never attempted. `store.compact` is the
same: its exclusive Store key cannot be taken while B's mount holds it shared. The
three-step repro above is therefore the SQLite (single-session, local) shape; on a shared
Store the lost adoption needs the conflicting row's session to be gone — a dead host whose
row no one can prove dead (§4.3) — which is exactly the foreign/uncertain residue the issue
sees.

Two-session PostgreSQL case: (i) with B's session alive, A's `branch.remove` is refused at
`session_lock` and the dead `RA` survives (nothing was judged, so nothing can have been
rolled back); (ii) after B closes, its row `RB` stays but its keys are gone, so A's next call
reaches `register_in`: it settles `RA`, refuses on `RB`, and today rolls the adoption back;
with the §6 sweep it commits the deletion and leaves `[RB]`. The §1.4 one-process fixture
cannot show (i): its single session holds the Branch key shared and the exclusive take
upgrades it, so it reaches `register_in` directly.

Observation only (never edit rows):

```sql
-- read-only triage, from gc-runbook.md §1
SELECT kind, scope_kind, scope_id, state, uncertain, phase, owner_runtime, owner_boot
  FROM gc_intent WHERE state <> 'done';
```

### 1.4 The same repro as a unit test (recommended, and needs no processes)

Both persistence test suites already build `GcIntent`s with fabricated owner evidence, so
two "hosts" can be simulated in one process:

* `engine/crates/layerfs-persistence/tests/gc/admission.rs:442-459` (`dead_runtime`,
  `dead_boot`, `dead_mount`) builds a *provably dead in this boot and namespace* owner;
  `:552` (`placed_mount`) builds one for an arbitrary `(namespace, boot)`.
* `tests/gc/admission.rs:582` (`a_cross_namespace_owner_stays_conservatively_live`) is the
  foreign-namespace row; `:468`
  (`a_dead_mount_owner_is_settled_and_does_not_hold_the_scope`) is the dead row.
* `tests/gc/admission.rs:824` / `:893` prove a *place*-dead row (newer machine incarnation /
  Sandbox generation) at removal — without owner evidence. They are the template for the
  place-proven counter-test in §6.3.

The red assertion that is missing today: after a *refused* call, the provably dead row must
be gone and the foreign row must remain.

```text
register mount(dead: pid:4294967295@0@ns:<this>, boot:<this_boot>:ws:1)
register mount(live-for-us: pid:1@1@ns:<other>, boot:<this_boot>:test:2)
gc_remove_branch(...)  -> Err(MountsActive[1 holder: op=2])
gc_intents(Branch)     == [op=2]      // today: [op=1, op=2]  <-- the defect
```

This one-process fixture is the SQLite shape. On PostgreSQL its `gc_register` calls run on
one session, whose shared Branch key upgrades to exclusive inside `session_lock`, so the
fixture reaches `register_in`; the real multi-host path has the second mount's session still
open and is refused at `session_lock` (§1.3, §4.4). §6.3 item 3 is the closed-session form.

### 1.5 Why the existing suite does not catch it

`tests/gc/admission.rs:468` registers a dead mount **and** a live mount, asserts the
refusal, releases the live one and then asserts the Branch removal succeeds with no intents
left. The first refusal silently loses the adoption; the second call adopts it again, so the
test is green for the wrong reason — it never inspects `gc_intents` between the two calls.

The PostgreSQL counterpart is worse than useless as written. `fence.rs:1102` records
`boot:0:test:50`; `parse_boot` (`gc/admission/intents.rs:298-300`) parses the leading hex id,
which is 0, and `owner_dead` filters a zero boot as *missing evidence* before the shared
Store rule (`intents.rs:362-364`). The row is therefore live because it has no boot evidence,
not because it is on another boot: the test would pass identically on SQLite. A real
shared-Store assertion must record a valid non-zero foreign boot (e.g. `this_boot() + 1`),
and it should be paired with the SQLite `an_earlier_boot_is_settled_on_a_local_store`
(`tests/gc/admission.rs:628`), which proves the same row *is* adopted on a local Store.

No test asserts that adoptions survive a refusal, on either backend.

### 1.6 PostgreSQL tests are opt-in **[tree]**

`tests/postgresql_gc/fence.rs:10`: "Needs `LAYERFS_TEST_POSTGRES_URL`; NOT_RUN without it."
The one shared anchor is `tests/support/pg/connection.rs:23-29`. Every PG test in this area
silently reports NOT_RUN on a machine without a server, so a CI
run that does not provision PostgreSQL cannot see any of the multi-owner behaviour — the
backend where a foreign host's row is permanent.

---

## 2. 根因

### 2.1 The call chain

All paths are relative to `engine/crates/layerfs-persistence/src/` unless a crate is named.

```text
workspace.mount          layerfs-store-service/src/workspace/bind/run.rs:217
                         (gc_register_mount; a PG Branch mount also enters
                          gc/admission/mount.rs:57-143, the one-message admission)
project.init             layerfs-project/src/import/run.rs:116
branch.merge             layerfs-store-service/src/history/branch.rs:209
                         (SharedIntent::begin -> history/gc_admission.rs:335)
branch.remove            layerfs-store-service/src/history/branch_remove.rs:37
                         (own retire-phase intent)
project.delete           control/crates/layerfs-store/src/data/project/delete/run.rs:603
                         (own intent; marker at :653)
store.compact            backend/postgresql/compact/run.rs:314
SQLite compact mark      gc/mark/objects.rs:301 (register_in, in the mark tx)
        |
        v
HistoryProvider::gc_register                  history/catalog.rs:425
        |
        v
gc::admission::intents::register              gc/admission/intents.rs:934
        |  register_mount(provider, intent, None)                    :935
        |  └─ gc/admission/mount.rs:57-143  one_message (PG Branch mount)
        |     admits, or gives its keys back and defers every refusal it
        |     cannot report exactly to register_separately          mount.rs:135-137
        |  └─ register_separately                                    :951-996
        |     SQLite: provider.write(|tx| register_in(tx,intent,false)) :956
        |     PG:     session_lock(keys)                            :958-962
        |             Mode::Admit for a mount, Mode::Write otherwise :963-966
        |             session.run_turn(..., register_in, ...)       :972-983
        |             on Err -> session_unlock(keys) BEFORE returning :991-992
        v
register_in                                   gc/admission/intents.rs:522-572
        |  validate_mount                                           :528
        |  let owners = OwnerView::now()                            :529
        |  let mut place = PlaceView::for_intent(intent)            :531
        |  settle_dead(tx, conflicts_for(tx, intent)?, postgres,    :532-538
        |              &owners, &mut place)?
        |  if !found.is_empty() { return Err(classify(&found)); }   :539-541
        v  (only reached when every conflict was settleable)
        INSERT ... ON CONFLICT(op_id) DO UPDATE                    :548-570
```

The one-message admission is the reason a PostgreSQL Branch mount refuses *without* losing
an adoption: it "admits only what the statement-by-statement registration would admit with
nothing to settle: it refuses whenever a live operation row conflicts, dead or not"
(`gc/admission/mount.rs:6-19`). It deletes nothing, so the defect lives in the delegated
`register_in`, never in the message itself.

`settle_dead` — `gc/admission/intents.rs:395-414`:

```rust
pub(super) fn settle_dead(
    tx: &Transaction<'_>,
    found: Vec<GcIntent>,
    shared_store: bool,
    owners: &OwnerView,
    place: &mut PlaceView,
) -> HistoryResult<Vec<GcIntent>> {
    let mut live = Vec::with_capacity(found.len());
    for mut intent in found {
        if place.settleable(tx, &intent, shared_store, owners)? {
            release_in(tx, &intent.op_id)?;              // :405
        } else {
            if place.liveness(tx, &intent, shared_store, owners)? == Liveness::Uncertain {
                intent.uncertain = true;
            }
            live.push(intent);
        }
    }
    Ok(live)
}
```

`settleable` is `PlaceView::settleable` (`gc/admission/place.rs:210-218`), not an
`OwnerView` method: owner evidence applies first (`place.rs:177-179`), then the place
authority (`machine_incarnation` / `sandbox_generation` / retired tombstone,
`place.rs:180-190`). `release_in` (`gc/admission/intents.rs:773-776`) is one statement,
`DELETE FROM gc_intent WHERE op_id=$1 AND state <> 'done' RETURNING op_id`
(`sql/sqlite/gc/intent/release.sql:3`).

### 2.2 The exact rollback mechanism

The admission write is **one** transaction, and its abort criterion is exactly the condition
under which the deletions were needed. Both backends roll back on any `Err` from the body:

* PostgreSQL — `backend/postgresql/session/transaction.rs:657-664`:

  ```rust
  Err(e) => {
      if rollback(state, &leftover).is_err() {
          state.quarantine();
          return Err(BackendError::Unknown.into());
      }
      state.work.rollbacks += 1;
      Err(e)
  }
  ```

  `register_in`'s `Err(HistoryError::MountsActive/BusyOp/Unresolved)` is not a backend error
  and is not special-cased, so it takes this branch unconditionally.
* SQLite — `backend/sqlite/session/transaction.rs:405-425`: the body's `Err` runs `ROLLBACK`
  before returning the error. `provider.write` is `session.run(true, ...)`
  (`history/statement/transaction.rs:63-76`), which only commits on `Ok`.

So the sequence inside one transaction is: delete `RA` → decide to refuse → raise → roll
back → return the refusal to the caller. The caller sees a clean `MountsActive`; the Store
is byte-identical to before the call.

Both backends also make the transaction expensive to repeat: PostgreSQL `Mode::Write` takes
the `store_lane` row `FOR UPDATE` in the `BEGIN` batch
(`backend/postgresql/session/profile.rs:50-63`, `:98`; documented in
`docs/architecture/engine/store/postgresql.md:5`), SQLite takes the writer admission
(`Session::run_decided` -> `admit_writer`, `backend/sqlite/session/transaction.rs:268-290`).
The admission of a mount is `Mode::Admit` and never takes the lane, and the sweep is the
same write class (it writes only `gc_intent`), so it does not have to pay a lane acquisition
either; see §6.2.5 and §7.2.

### 2.3 The design gap

The rollback is there for a good reason (see §4.1): a refused call must leave **no intent of
its own** and **no marker**. But the deletions in `settle_dead` are not part of that
guarantee — they are facts about *other* owners' rows, computed from committed state. The
code issues them inside the transaction whose abort criterion is "there is still a
conflict", so a mixed conflict set (my dead row + another host's unprovable row) is
guaranteed to discard the part it could fix. The refusal is decided *after* the deletions
precisely so that the reported holders are the post-adoption set — and then that ordering is
undone by the rollback.

### 2.4 On PostgreSQL the removal marker never adopts at all **[code]**

`admit()` — `gc/admission/removal.rs:20-67`:

```rust
let mut place = PlaceView::for_intent(intent);                      // :32
if postgres {
    lock_store_shared(tx, catalog)?;                               // :35
    if hold_project { lock_scope(tx, catalog, 2, stack.as_slice(), true)?; } // :36-38
    let mut live = Vec::new();
    for intent in query(tx, statement, scope.clone())? {           // :40
        if place.settleable(tx, &intent, postgres, owners)? { continue; } // :41
        ...                                                        // :44-48
        live.push(intent);
    }
    if !live.is_empty() { return Err(classify(&live)); }           // :50-52
    lock_scope(tx, catalog, exclusive.0, exclusive.1, false)?;     // :53
}
epoch_hold(tx, postgres, stack)?;                                  // :55
let found = settle_dead(tx, query(tx, statement, scope)?, ...)?;   // :56-62
if !found.is_empty() { return Err(classify(&found)); }             // :63-65
```

On PostgreSQL the pre-scan refuses as soon as **any** row is not settleable, i.e. before a
single `DELETE` is issued. So for PG the `settle_dead` at `:56` only runs when *every*
conflicting row is settleable; it then deletes them all and `found` is empty. The second
refusal at `:63-65` is unreachable on PG (the transaction is `READ COMMITTED`, not
repeatable-read, so a new row *could* appear — but the exclusive scope key taken at `:53`
excludes every session that could insert one; a session that held the shared key first
makes `:53` itself fail). Net effect on PG: in a mixed set, **the removal marker transaction
adopts nothing.** The only place a `branch.remove`/`project.delete` can lose an adoption on
PG is its *own* pre-registered intent, which is `register_in` again
(`history/branch_remove.rs:37`, `data/project/delete/run.rs:603`).

`project.hide_path` has no pre-registration at all
(`engine/crates/layerfs-store-service/src/families/project.rs:89-105`: it builds a fresh
`project_removal` and calls `gc_remove_path` at `:96`), so on SQLite it loses adoptions at
`removal.rs:56-65`, and on PG it simply never adopts. The removal markers are written after
`admit()` in the same transaction: `removal.rs:97` (`branch_retired`), `:142`
(`layer_stack_retired`), `:149-242` (`path_removed` + the epoch bump).

---

## 3. 影响面

### 3.1 Which row blocks which call

Conflict queries are `engine/crates/layerfs-persistence/sql/sqlite/gc/intent_scope/{ops,all}_{store,project,branch}.sql`
(the shared texts are portable and PostgreSQL runs them unchanged; only some keys are
overridden — `backend/sqlite/history.rs:219-243`, `backend/postgresql/history/statements.rs:16-41`).
`ops_*` is used for shared intents (mount/init/merge) and excludes `mount`; `all_*` is used
for exclusive intents (removal/compaction) and includes every kind.

| Call | Intent | Scope | Query | Blocked by a leftover row of |
| --- | --- | --- | --- | --- |
| `workspace.mount` | mount (shared) | branch | `ops_branch` | init/merge/removal/compaction in store scope, or the project, or the branch |
| `project.init` | init (shared) | project | `ops_project` | the same set at project scope |
| `branch.merge` | merge (shared) | project | `ops_project` | same |
| `branch.remove` | removal (exclusive) | branch | `all_branch` | **any** store-scope row + any project/branch row of that stack (including other hosts' mount rows) |
| `project.delete` | removal (exclusive) | project | `all_project` | any store-scope row + project/branch rows of the stack |
| `project.hide_path` | removal (exclusive) | project | `all_project` | same |
| `store.compact` | compaction (exclusive) | store | `all_store` | **every** live row in the Store, any scope or kind |

Two consequences worth stating separately:

* A single store-scope orphan (a dead compaction) blocks **every** `branch.remove` and
  `project.delete` in the Store, because `all_branch`/`all_project` include
  `scope_kind='store'` (`all_branch.sql:7`).
* A single mount orphan blocks **every** `store.compact`, because `all_store` includes
  `scope_kind='branch'`. Since `store.compact` is also the only supported cleaner of a dead
  *compaction* op (`#776` path, §7.1), the two kinds of orphan can hold each other up.

Refusal names as the SDK sees them (`engine/crates/layerfs-store-service/src/lookup.rs:54-56`):
`MountsActive`, `Busy` (from `BusyOp`), `Unresolved`.

### 3.2 Multi-host PostgreSQL: permanent

* `owner_dead` (`gc/admission/intents.rs:348-387`) proves an owner gone only when the
  recorded `owner_boot` equals this process's boot (`:368-369`) **and** the recorded PID
  namespace equals this process's (`:375-377`), then probes `/proc` for the pid and start
  time (`:381-386`). On a *shared* Store, another boot is deliberately treated as live
  (`return !shared_store`, `:369`).
* The place authority does not change that on a shared Store: a place proof is
  downgraded to `Uncertain`, never `Dead` (`gc/admission/place.rs:187`), so a
  foreign-placement row is reported `Unresolved` (and only an operator settles it), never
  adopted.
* Therefore on PostgreSQL a row is adoptable only by a process on the same boot **and** in
  the same PID namespace as the dead owner. Everything else — another machine, another
  Sandbox on the same machine, the same machine after a reboot — is permanently live.
* Combined with §2.2, even the adoptable subset is thrown away on every refusal. The refusal
  set can therefore never shrink by itself, and since each refusal is caused by a row that
  no caller can clear automatically, the scope stays blocked until an operator releases a
  row with `store.repair_mount_holders` (§3.3) — or, for a dead foreign compaction that
  recorded its `gc_op`, until the next `store.compact` runs `#776`'s recovery.

### 3.3 The operator path is shipped: `store.repair_mount_holders` **[tree]**

`OwnerView::dead`'s doc comment (`intents.rs:334-335`) and the issue name
`gc_mark_uncertain` + `gc_release` as the operator path. Those are internal trait methods
(`history/catalog.rs:438-452`; the operator call uses `gc_mark_uncertain` and the
`done`-retaining `gc_release_done`, `:442-452`), but since the 2.0 call surface landed they
are reachable through one shipped call:

* `store` lists 13 calls (`api/crates/layerfs-api/src/families/store/mod.rs:15-30`); the
  operator surface is `maintenance::repair_mount_holders::CALL` at `:28`.
* Its actions are `list`, `preview`, `settle`, `release`, `settle_legacy`, `audit`
  (`api/crates/layerfs-api/src/families/store/maintenance/repair_mount_holders.rs:1-9`,
  `:96`); the CALL is declared at `:84-103`.
* The side that holds the Store reads only the Branch-scope Mount/Init/Merge/Removal rows
  and the project-scope Init/Merge/Removal rows
  (`control/crates/layerfs-store/src/admin/maintenance/repair_mount_holders.rs:192-214`),
  judges each with the **same owner check and place view admission uses** (`:192-241`,
  judging through `gc_admission::liveness`,
  `engine/crates/layerfs-store-service/src/history/gc_admission.rs:402-415` ->
  `gc/admission/authority.rs:121-133`), then:
  * `settle` marks one op uncertain, refuses a holder that still looks `live` unless
    `--force` (`:278-311`);
  * `release` requires a settled row and calls `gc_release_done`, which retains the row as
    the durable `done` audit (`:248-263`); `settle_legacy` marks only mount rows without
    owner or place evidence (`:219-231`).
* The surface test `api/crates/layerfs-api/tests/calls/gc.rs:867`
  (`store_repair_mount_holders_is_an_explicit_two_step_operator_call`) exercises preview,
  settle, release, `settle_legacy` and the audit page.
* The runbook names it too: `gc-runbook.md:156` says to read the retained `done` rows with
  `layerfs store repair-mount-holders <store>/<project> <branch> audit`.

So the documented escape hatch is operable for every **Branch-scope** intent kind this
dossier cares about, including a row from another host or another boot, and for a
project-scope removal as long as the project still has a Branch to name. It is not
operable for a store-scope compaction row (never listed, `NotFound` at `:236-241`, and
`repair_at` requires a Branch name, `:138`) or for a branch-less project. A dead foreign
compaction that wrote its `gc_op` is cleared automatically by `#776`
(`backend/postgresql/compact/cleanup.rs:118-151,246`); a compaction intent orphaned between
`gc_register` and the `gc_op` write (`backend/postgresql/compact/run.rs:314` precedes Phase
M) is cleared by the **next registration's own tx1** when its owner is provable — but only
if that registration commits: a tx1 that rolled back after the settle (a non-row failure
later in the transaction) leaves the row to that call's own sweep, which then performs the
clear (§6.2.2). A store-scope compaction row is the Store's only live row while it lives —
its registration required `all_store` to hold nothing else and its own Store key stays
exclusive until `gc_release` (`intents.rs:584-600`, `compact/run.rs:289-322`) — so a
row-refusal case in which it reaches a conflict set does not exist: every registration
conflicts with store-scope rows and that exclusive Store key blocks concurrent inserts, so
the residue is the Store's only row. The sweep clears it only in the rolled-back-tx1 edge
above, never as the ordinary automatic clearer. A foreign or uncertain one is never
settleable and has no shipped clearer unless `#776` recorded its `gc_op`. What remains true
is narrower: the Store never clears a foreign/uncertain mount/init/merge/removal row
**automatically**; a human must run `store.repair_mount_holders settle [--force]` and then
`release` (or `settle_legacy` for a
legacy mount row), one op per call. Option D (§5.5) is therefore already half-shipped, and
the gap it leaves is automation, not surface.

Three automatic paths already exist; only the `#776` one clears another host's row. A dead
foreign compaction with a `gc_op` is resolved by `#776` (`cleanup.rs:118-151,246`). The
other two are owner/machine-scoped, and neither reaches a foreign or uncertain row on a
shared Store. A forced `sandbox.remove` calls `end_mount`
(`control/crates/layerfs-store/src/admin/route/mount_intents.rs:18-42`), which releases or
marks uncertain the mount intent that Workspace left — the owning side, by workspace id. A
machine start calls `reconcile_machine`
(`control/crates/layerfs-sandbox/src/users.rs:135`,
`gc/admission/authority.rs:135-175`), which settles the intents at *that machine* that its
new ordered incarnation proves dead; on a shared Store the place proof is `Uncertain`
(`place.rs:187`), so it counts them as held instead of releasing them, and on a local Store
it releases its own. Clearing another host's mount/init/merge/removal row, or an uncertain
row, is exactly what the Branch-scoped `store.repair_mount_holders` is for.

`store.status` still does not surface dangling rows: its `holders` come from home leases
(`control/crates/layerfs-store/src/admin/status/live.rs:210-212`), no statement under
`admin/status/` reads `gc_intent`, and a dangling row is visible only in a refusal's holder
list or in `store.repair_mount_holders list`.

### 3.4 SQLite: same code, a narrower effect

Same `register_in`/`settle_dead`/rollback. Differences:

* `dead()` is called with `shared_store = false`, so a **different boot is dead**
  (`:368-369`): that is SQLite's extra owner-evidence clearance over PostgreSQL. A
  same-boot row is still probed only in this process's own PID namespace (`:375-377`),
  and an `uncertain` row is never adopted (`place.rs:210-218`); both refuse exactly as on
  a shared Store, because the namespace test is not gated on `shared_store` (`:375-377`)
  and only a place proof is (`place.rs:187`). Every same-boot, same-namespace orphan that
  is not `uncertain` is adoptable by the very next call.
* For that same-namespace subset the failure is therefore "the adoption is delayed by
  one call", not "the Store is stuck" — provided a later call is ever made that is not
  refused. It also means a refused call burns a delete + rollback per attempt (write
  amplification, no correctness loss).
* The permanent SQLite cases are an `uncertain` row and a same-boot owner in another PID
  namespace. `settleable` requires `!intent.uncertain` and a proven-dead owner
  (`gc/admission/place.rs:210-218`), so an uncertain row is never adopted by an observer,
  and `release_or_mark`
  (`engine/crates/layerfs-store-service/src/history/gc_admission.rs:293-301`) creates exactly
  such a row when a release fails; a container's row is unprovable because `owner_dead`
  never probes a foreign namespace (`intents.rs:375-377`). On SQLite the owning process can
  still clear its own row (it is local and in its own namespace); if that process is gone,
  only `store.repair_mount_holders` settles it.
* `mark_for_compaction` (`gc/mark/objects.rs:289-322`) registers the compaction intent
  **inside** the mark transaction (`:302`), which is rolled back on a `none` decision
  (`Completion::Rollback`, `:313`). A settle performed there is discarded by design; on
  SQLite that is tolerable (the next call by the same process adopts it — its row is
  same-boot, same-namespace), and it is one more reason the fix must not rely on a
  transaction the caller may abort (§5.3/§6).

### 3.5 Not affected

Reads, commits, publishes and other one-shot SDK calls hold no presence lock and scan no
`gc_intent` rows (`LayerFS-GC-spec.md` §5.2). The damage is confined to the four GC calls'
admission and to `workspace.mount` / `project.init` / `branch.merge`, which register
intents.

---

## 4. 难点

### 4.1 What the rollback actually protects (and what it does not)

The rollback is load-bearing for four invariants:

* **I1 — no orphan intent of a refused call.** The `INSERT` is the last statement of the
  transaction (`intents.rs:548-570`), and its `ON CONFLICT(op_id) DO UPDATE` rewrites the
  predecessor's ownership evidence (`sql/sqlite/gc/intent/insert.sql:10-24`). If a refused
  call could keep that write, the call would leave a row that blocks the scope forever, and
  a retry-reused `op_id` would transfer a *dead* row's ownership to a *live* process (the
  table is `UNIQUE (scope_kind, scope_id, owner_boot)`, `sql/sqlite/schema/gc.sql:33-58`).
  The rollback guarantees the row is inserted iff the admission is granted.
* **I2 — no marker of a refused removal.** `remove_branch`/`delete_stack`/`remove_path`
  write the marker *after* `admit()` in the same transaction
  (`gc/admission/removal.rs:97`, `:142`, `:149-242`; tables `branch_retired`,
  `layer_stack_retired`, `path_removed`, `sql/sqlite/schema/gc.sql:1,8,15`). A leaked
  `branch_retired`/`path_removed` row cannot be undone (runbook §4), so the refusal must
  abort the marker too.
* **I3 — no compaction residue on `none`.** `kept_node` rows, the intent and the visited
  scratch are one transaction (`gc/mark/objects.rs:289-322`, D3 in `gc-runbook.md` §9).
* **I4 — no epoch bump / no partial removal state** (`project_epoch`,
  `sql/sqlite/schema/gc.sql:26`).

None of I1–I4 says anything about the *deletion of another owner's provably dead row*. That
deletion is independent of the caller's admission: it neither grants this call anything nor
records anything about it. Committing it before returning the refusal violates none of the
four.

The subtlety is the reverse direction: a re-read is **not** a guard. A retry reuses the same
`op_id` (`INSERT ... ON CONFLICT(op_id) DO UPDATE`, `sql/sqlite/gc/intent/insert.sql:10-24`),
so between the sweep's `SELECT` and its `DELETE` another session can rewrite the scanned row
to a live owner. The delete is by `op_id` alone (`sql/sqlite/gc/intent/release.sql:3`), and
the row says nothing about which tuple was judged, so the retry's live row is silently
deleted; the live mount then loses its holder row and a later removal can retire its Branch.
Re-querying inside the sweep's transaction does not close the window: `READ COMMITTED` takes
a fresh snapshot per statement, so a retry can commit after the last check and before the
delete. The sweep must therefore lock the conflict set before it judges: on PostgreSQL a
plain tuple CAS is **not** sufficient. Of the five members (`op_id, owner_runtime,
owner_boot, evidence, updated_ms`) a same-owner re-registration only has to change
`updated_ms` (`insert.sql:12-22` keeps `kind`/scope and rewrites the rest from the same
intent), and `now_ms` is millisecond (`intents.rs:92-98`), so a retry that lands in the same
millisecond as the judged row's last write writes a byte-identical row: the CAS matches, the
DELETE removes the live row, and the sweep reports one released. SQLite is safe because its
single writer serialises the retry inside the sweep's write transaction; PostgreSQL
`READ COMMITTED` is not. The sweep on PostgreSQL must therefore take `SELECT … FOR UPDATE`
on the candidate rows **before** judging: a retry that reaches the row first makes the sweep
wait, re-read and judge the retry's live row, while one that arrives after the lock blocks,
the sweep deletes the dead row and commits, and the retry's `INSERT … ON CONFLICT` then
inserts a fresh live row. The tuple CAS — compare-and-set with a row-count check,
`IS NOT DISTINCT FROM` for the nullable members — and
`AND state <> 'done' AND uncertain = 0` (SQLite) / `AND state <> 'done' AND NOT uncertain`
(PostgreSQL) stay as the second belt (and as the whole guard on SQLite). A zero-row delete means
"changed, keep it". Three of those five columns are nullable (`owner_runtime`, `owner_boot`,
`evidence`; `sql/sqlite/schema/gc.sql:47-48,55`; `op_id` and `updated_ms` are `NOT NULL`,
`:34,56`), so every comparison must be `IS NOT DISTINCT FROM` (SQLite `IS`): a plain
`col = $n` never matches a NULL, and the common row — a mount with no place tokens
(`bindings.rs:63-72`) — has a NULL `evidence`. The delete also keeps
`state <> 'done'` and adds `uncertain = 0` on SQLite, `NOT uncertain` on PostgreSQL
(`uncertain` is `INTEGER` at `sql/sqlite/schema/gc.sql:50` and `BOOLEAN` at
`sql/postgresql/schema/gc.sql:43`): `gc_mark_uncertain`
(`sql/sqlite/gc/intent/uncertain.sql:2`) rewrites `state`, `uncertain` and `updated_ms`,
and a mark that lands in the same millisecond as the row's last write leaves the stamp
equal, so the flag is the only thing that tells the settled row apart from the one judged.
The advisory keys are not a substitute: a mount/init/merge holds only *shared* keys
(`gc/admission/advisory.rs:58-137`), so a same-kind retry is not excluded; a
`branch.remove`/`project.delete` sweep does run while that call's own intent keys are held
(§7.2), but a `project.hide_path` sweep is keyless. The row lock above, not these keys, is
what closes the sweep's window on PostgreSQL; tx1 keeps the `op_id`-only delete and its
window is pre-existing (§8 item 10). It does not make the sweep deadlock-free: a removal
marker's `settle_dead` deletes the shared dead rows in its own unordered order, so a sweep
ordered by `op_id` can form a cycle with it over two or more rows (§6.2.1, §7.2). It must
also build the *same place view*:
`PlaceView::for_intent(intent)`
(`gc/admission/place.rs:92-116`) for a refused mount/init/merge, whose own place is the
fallback; for a removal intent (which records no
place) the two constructors coincide, so a removal-based test cannot prove the constructor
(§6.3 item 2).

**This lock belongs to the sweep (tx2), not to the admitted path.** `register_in` (`:522`)
and `admit` (`removal.rs:20`) call the same `settle_dead` (`:532`, `removal.rs:56`), which
judges the *scanned* owner tokens and then deletes by `op_id` through `release_in` (`:405`,
`:773-776`). On PostgreSQL `READ COMMITTED` a retry that UPSERTs that `op_id`
(`insert.sql:10-24`) between the scan and the delete loses its live row when tx1 commits,
and the shared keys do not exclude a same-kind retry. That window is pre-existing, not
created or closed by Option A, and Option A leaves `settle_dead`/`release_in` untouched
(§6.2 item 4, §6.4), so it is tracked separately as its own issue (§8 item 10). The sweep
must therefore not reuse `settle_dead`'s applier; it needs its own tuple-conditioned one
(§6.2 item 1).

### 4.2 Crash windows

| Crash point | Persisted | Observed by the caller | Safe? |
| --- | --- | --- | --- |
| during the admission transaction | nothing | connection lost / `Unknown` | yes — retry is idempotent |
| after the rollback, before the sweep commits | nothing | refusal (or `Unknown`) | yes — same as today |
| during the sweep | nothing (its tx aborts) | refusal (or `Unknown`) | yes |
| after the sweep commits, before the reply | the adoptions | the reply is lost (`Unknown`) | yes — dead rows gone, no intent, retry converges |
| sweep `COMMIT` reply lost (`#776`) | unknown | `Unknown` | legal in both states; only the *reported* refusal degrades to `Unknown` |

So no window can produce a wrong state; the worst case is "the work is not done yet" or
"the caller learns `Unknown` instead of `MountsActive`". This is the strongest argument for
the chosen option: the failure mode is bounded by construction, because deleting a provably
dead row is idempotent and grants nothing.

### 4.3 The limits of "prove dead" (and why they are not part of the fix)

* **Another boot** on a shared Store is live by decision (`intents.rs:368-369`) — a rebooted
  host can never clear its own previous-boot rows, and neither can anyone else
  automatically.
* **Another PID namespace** is never probed (`:375-377`): `/proc` may be a filtered view and
  another user's processes may be unreadable, so absence is not proof. Containers on one
  kernel share `boot_id` but not the namespace inode, so *every* container-to-container row
  is unprovable, and a restarted container gets a fresh namespace for its own old rows too.
* **A place proof on a shared Store** is `Uncertain`, never `Dead` (`place.rs:187`): two
  running copies of one home (a cloned home) mint tokens with the same home id, so a newer
  start does not prove the older holder gone; the row is reported `Unresolved` and an
  operator settles it.
* **`uncertain` rows** are never adopted (`place.rs:210-218`), by design: the flag is the
  evidence that an operation may not have finished.
* **Missing or malformed owner evidence** is live forever: `owner_dead` returns `false` when
  `runtime`/`boot` is `None` or does not parse (`:354-360`), and a zero or unparsable boot
  id is missing evidence, not an earlier boot (`:362-364`). `GcIntent::operation`
  (compaction) leaves them `None` unless the caller fills them; control does
  (`control/crates/layerfs-store/src/admin/maintenance/compact.rs:438,505` via
  `owner_tokens`), but a legacy or third-party caller can create a row that nothing can ever
  settle.
* There is **no clock-based liveness**: `updated_ms` is written at insert and refreshed by
  each retry's UPSERT (`sql/sqlite/gc/intent/insert.sql:22`), not by a heartbeat, and the
  runbook states the rule explicitly ("Liveness comes from the recorded owner, not the
  clock", `gc-runbook.md` §2 item 1).

Consequence for the issue's goal: committing adoptions makes a host clear **its own**
same-boot, same-namespace residue. It cannot clear another host's, a rebooted host's, or a
destroyed container's automatically; `store.repair_mount_holders` can, by hand. §6 therefore
fixes the rollback defect and §8.1/§7.4 name the remaining gap explicitly, because whether
the chaos seeds turn green depends on which kind of residue the harness produces.

### 4.4 Test determinism

* The suite cannot see the defect (§1.5); a regression test must assert the post-refusal row
  set, not just "the second call succeeds".
* PostgreSQL tests need `LAYERFS_TEST_POSTGRES_URL` and are NOT_RUN otherwise (§1.6), so the
  backend where the reported cross-host case is permanent is the one that can silently not
  run. Two NOT_RUN classes must not be conflated: **server absent** means the case did not
  run, so the acceptance is unmet and cannot be reported as passed; a **guard
  precondition** — a measured default below the 1 s floor (§6.3 item 8b) or a
  pooled/multi-host URL that cannot name the engine's backend — is a deliberate skip of an
  otherwise applicable case, not a failure of the code under test, but it is an unmet
  acceptance item, never a pass.
* Neither class is visible by default, so the acceptance fixes a sink instead of assuming
  the line is seen. The skip today is one fixed, case-less `eprintln!` + `None` in
  `tests/support/pg/connection.rs:23-29` (the same string in `chains.rs:25-31`, and the
  `doctor.rs:23-29` variable form), and each caller returns early, so libtest records the
  test as `ok`. The helper takes no case id, and the exact
  `NOT_RUN: LAYERFS_TEST_POSTGRES_URL is unset` text is copied at 17 sites in this crate's
  `tests/` (15 outside the two helpers `connection.rs:26`/`chains.rs:28`; the other crates
  have their own copies and their own sinks), so no line can name a case no matter what the
  lane does with it. The skip must travel with an identity: `url(case)` at the helpers,
  `url_or_skip(item, case)` for the fifteen copies, and a `skip(case, reason)` that prints
  `NOT_RUN[<case>]: <reason>` with `<case>` the §6.3 table id (`<item>/<name>`). A counted
  case also ends with a matching `pass(case)`, which prints `PASS[<case>]`; it is one
  `#[test]` named for its id, so the runner's id-named status line records the same pass
  where the lane does not forward test output (libtest's `test ... ok` line under the
  harness; nextest's `PASS [...]` line). Three lanes print the skip line, not one: the
  Store harness `tools/ci/test_store_ext4.sh --quick|--full`
  (`.github/workflows/store-ext4.yml:117,205`; nothing after the harness's own `--`, the
  only place it forwards to cargo `test_store_ext4.sh:79,86,293-305`, documented `:57`), the
  push `fast` nextest lane (`.github/workflows/ci.yml:142-147`) and the nightly nextest lane
  (`.github/workflows/nightly.yml:49-54`) — `tools/ci_tests.py`'s `fast` lane is every
  integration target minus the nightly and mount groups, so both run this crate's binaries
  and provision no server. In all three the line is captured unless the case asks for it
  (libtest's `-- --nocapture`, nextest's `--no-capture`), and the harness's only summary is
  the mode banner (`test_store_ext4.sh:390`); no report file or step-summary mechanism
  exists in this tree. `-- --nocapture` alone does not pair the line with a case either:
  libtest prints its newline-less `test <name> ... ` header on stdout before the case runs,
  while `eprintln!` goes straight to stderr, so a case-less `NOT_RUN: …` text lands before
  (or ahead of) the header. Acceptance therefore fixes the skip's shape as above, the
  `full-postgresql` step adds `-- --nocapture`
  (`.github/workflows/store-ext4.yml:205` → `test_store_ext4.sh --full -- --nocapture`),
  and a small parser over that log requires one record per table id: `PASS[<case>]` (or
  the runner's id-named status line where test output is not forwarded — libtest's
  `test <module>::<case> ... ok` in the harness, nextest's `PASS [...]` line on `fast`) for
  a pass and `NOT_RUN[<case>]: <reason>` for a skip. An id with neither record — a
  filtered-out test, a case-less early return (the `fs_calls` probe), a binary the lane
  never invoked — is unmet, never counted as a pass. The sqlite ids live in
  `layerfs-persistence`'s `gc` binary, which `store-ext4 --full` and `fast` run; the
  `--quick` module subset (`test_store_ext4.sh:396-408`) and `nightly`'s slow/heavy targets
  do not invoke it. §6.3 closes with the per-case verdict: **cases *S* PASS, *N*
  NOT_RUN/unmet; an item is unmet when any of its cases is one of the *N*, and an unmet
  item means NOT_COMPLETE, never PASS.**
* Chaos is the wrong primary gate here: it is multi-process, multi-host, seed-dependent, and
  its kill granularity changes the verdict (§8.1). The two-row test in §1.4 is deterministic
  in one process, runs on both backends, and fails exactly on the missing adoption.
* "Two hosts" can be modelled inside one test process in two ways: fabricated owner tokens
  (sufficient for this defect, precedent `placed_mount`), or real sessions on the same
  schema. For the PostgreSQL test the row-owner sessions must be **closed** before the
  removal intent is registered: a live session's shared Branch key refuses the removal's
  exclusive session key in `session_lock` (`gc/admission/advisory.rs:58-137,142-190`)
  before `register_in` runs, so a still-open second session never reaches the settle (§6.3
  item 3). Fabricated tokens plus disposable sessions keep the shape honest without relying
  on that upgrade rule. The same rule is why §1.3/§1.4's one-session fixture reaches
  `register_in` at all: one session's shared→exclusive upgrade succeeds, so it exercises
  the rollback, not the PostgreSQL refusal point.
* Crash injection needs a seam, and the product-boundary guard refuses `#[cfg(test)]` hooks
  in `src/` (`internals.rs:1-4`), so the seam is a `pub fn` in `internals.rs` (precedent
  `internals::register_separately`, `:212`), not a provider decorator. A decorator cannot
  pause *between* `register_separately`'s tx1 and tx2, and a row-lock pause blocks tx1
  itself (tx1 deletes the same rows). The assertions are the two states in §4.2, not
  process death itself; §6.3 item 5 pins the seam and what it must prove.

### 4.5 Cost of a second transaction

The admission path is on the mount hot path (`workspace/bind/run.rs:217`, once per Workspace
bind) and is measured: `engine/crates/layerfs-store-service/tests/round_trips/fs_calls.rs`
(W0, the `store.bind` phase at `:424-440`, pins checked by
`tests/support/verify/round_trips.rs:709-731`) counts round trips, statements and
transactions per scenario including the bind. An unconditional second write transaction adds
a `BEGIN`+`COMMIT` (2 round trips; no lane with `Mode::Admit`, §6.2.5) to *every* mount, on
top of a second SQLite writer admission. That is why the chosen option runs the sweep
**only on the failure path** (§6.2) and why the mount fast path must be asserted unchanged.

---

## 5. 方案候选

### 5.0 Common constraints

* The fix must not change `owner_dead`/`settleable`: the conservative cross-boot/namespace
  rule is the design (the `#748` guard rails, §7.4), and a fix that starts adopting foreign
  rows would be a correctness regression, not a bug fix.
* No behaviour may depend on a transaction that a caller may abort by design —
  `mark_for_compaction`'s `Completion::Rollback` (§3.4).
* No automatic retry of a decision (`AGENTS.md` §4). Persisting a side effect that was
  already discovered is not a retry of the decision; re-running the admission scan *is*.
* The frozen spec (`core/docs/issues/project-41/LayerFS-GC-spec.md` §5.1/§5.2) already says
  a "provably dead, certain op is adopted" (spec `:483-484`); it does not say in which
  transaction, so options A/B need no amendment. Any change to the evidence model (option C)
  does.
* The sweep must see the same place authority this admission saw. `PlaceView::for_intent`
  merges the caller's own place with the thread-scoped view (`gc/admission/place.rs:92-116`);
  `PlaceView::supplied()` (`:87-89`, used by `authority::liveness`, `authority.rs:121-133`)
  drops the caller's fallback. For a removal intent, which records no place
  (`engine/crates/layerfs-store-service/src/history/gc_admission.rs:116-130`), the two are
  the same view; the constructor is only observable for a refused mount/init/merge, whose
  own place is the fallback (§6.3 item 2).

### 5.1 Option A — commit the adoptions, then refuse (two-phase settle)

Attempt the admission exactly as today (one transaction). If it fails, run an **idempotent,
row-locked (PostgreSQL) and tuple-guarded sweep in its own transaction** that deletes the
conflicting rows this process can prove dead, then return the original refusal.

```text
tx1  admission (unchanged)        scan -> settle -> refuse -> ROLLBACK
tx2  sweep (new, only on failure) scan -> settle -> COMMIT
     return the tx1 refusal
```

* Correctness: I1–I4 untouched (the insert and the marker stay in tx1; tx2 writes only other
  owners' dead rows). On PostgreSQL the sweep locks the candidate rows (`SELECT … FOR
  UPDATE`) before it judges and deletes against the tuple it judged, so a retry-reused
  `op_id` that turns the row live between the scan and the delete either blocks and
  re-inserts after the sweep's delete or is judged live (§4.1); the tuple alone would not
  survive a same-owner, same-millisecond re-registration, so the lock is the guarantee and
  the CAS the second belt. That guarantee is tx2's; `tx1` is unchanged and its `settle_dead`
  still deletes the judged rows by `op_id` in the same window — a pre-existing race this
  option neither fixes nor widens (§4.1, §6.4, §8 item 10).
* Crash safety: §4.2 table — every window is either "nothing happened" or "dead rows
  deleted, no intent, no marker".
* Cost: **zero** on the admitted path; one short write transaction (no lane acquisition,
  §6.2.5) per *refused* admission. The sweep is not gated on the released count (§6.2.5), so
  a purely-live refusal (a healthy holder that is not settleable) pays the same one short
  transaction; §6.3 item 7 measures that.
* Blast radius: `register_separately` (not `register`) plus the three removal entry points,
  the sweep, its `settle_dead_tuple` applier and its per-backend scan (`intent_row` plus two
  raw cells) in `gc/admission/intents.rs` and its `removal` submodule, six PostgreSQL
  `*_locked` scan texts and two tuple-`DELETE` texts with their arms in
  `backend/postgresql/history/statements.rs` (and `backend/sqlite/history.rs` for the SQLite
  `release_tuple` text), the `internals.rs` test seam and its public carrier mirror (§6.2
  item 1; §6.3 items 5, 8a), and `backend/seam.rs` for the `pub(crate)` `Param`/`Value`
  conversion the mirror reads (`Param`, `:285`, cannot be named by a `pub fn` and cannot be
  re-exported).
  No change to `GcIntent`, to `intent_row`'s fifteen columns, or to the shipped
  `all_*`/`ops_*` texts, no new error type, no wire change.
* Weakness: the Store does work that the caller cannot observe; if an operator watches the
  row set they will see rows disappear on a refused call (that is the point, but it must be
  documented). Also, the second transaction runs after the first was rolled back, so the
  total work on a refusal is two scans.
* Placement: for `register_separately` the sweep runs **before the admission's advisory
  keys are released** (`intents.rs:991-992`), so a concurrent registration that needs a
  conflicting exclusive key is refused; that is a cheap extra exclusion, not the guarantee.
  A sweep placed in `register()` would run with no key held (`:934-935`; `mount.rs:36-46`).
  Removal sweeps differ: the marker transaction's transaction-scoped keys are already gone
  when the wrapper runs, and `project.hide_path` holds no key at any point, so that sweep
  relies on the row lock and tuple guard alone; `branch.remove`/`project.delete` still hold
  their own intent's session keys there (§6.2.2, §7.2).

### 5.2 Variant A1 — sweep first, then decide (uniform two-phase)

Always run the sweep before the admission transaction:

```text
tx1  settle (own tx, commits)     tx2  admission (scan -> insert or refuse)
```

* Correctness: identical outcome, and arguably cleaner to review — the decision sees a Store
  in which the adoptions already happened, and the "second transaction" is not a reaction to
  an error.
* Cost: **+1 write transaction on every admission**, including the mount fast path (§4.5);
  on PostgreSQL that is +2 round trips per bind even with the sweep in `Mode::Admit` (off the
  lane, §6.2.5), and the fast path can only be preserved with an extra read probe, which
  itself costs a round trip.
* Weakness: it also changes `mark_for_compaction`'s structure (the sweep has to move out of
  the mark transaction), i.e. a bigger diff for the same observable behaviour.

### 5.3 Option B — adopt-and-refuse as a typed partial result (commit-and-refuse in one tx)

Return the refusal as **data** from the transaction body so the session commits before the
error is raised, e.g. body returns `Ok(AdmissionOutcome::Refused(error))`, the session
commits, and the wrapper returns `Err(error)`.

* Correctness: strongest atomicity — the adoptions and the refusal decision are one commit,
  so there is no window at all and only the admission's own lane cost.
* Cost: a new commit-on-refusal facility in **both** session layers (`Session::run_mode`,
  `Session::run_decided`), a changed `register_in` contract, and a signature fork through
  `provider.write`/`register`/`register_separately`/`admit` and their call sites.
* **Blocker 1:** it cannot work for `mark_for_compaction` (`gc/mark/objects.rs:289-322`),
  whose transaction is deliberately rolled back for `none`. The adoption would be discarded
  there, so that call site needs a hoisted sweep anyway — at which point the design has
  converged to A1 plus extra machinery.
* **Blocker 2:** the PostgreSQL Branch-mount one-message admission
  (`gc/admission/mount.rs:57-143`) is a pipelined message whose "refuse" outcome is decided
  on the server (`backend/postgresql/history/mount.rs`); making it commit the adopts and
  refuse in one message means changing that protocol too.
* Verdict: rejected as the primary shape; keep it as a note if a future change removes the
  `none`-rollback pattern.

### 5.4 Option C — presence evidence: let any host prove the owner gone

Record per-intent **server-side** presence evidence and use it instead of the client-side
pid/boot/namespace probe:

* **C1 (backend identity).** Store the PostgreSQL backend identity that owns the row —
  `pid`, `backend_start`, `usename` — the exact triple `#776` already records in `gc_op`
  for compactions (`gc_op` columns; `store_key_held_by`
  `gc/admission/intents.rs:840-864`; `resolve_lost_commit`
  `backend/postgresql/compact/cleanup.rs:118-151`, which matches `pg_stat_activity` on
  `(pid, backend_start, usename, datname)`). Any host can then prove the owner gone: no
  such backend in `pg_stat_activity`, and/or no advisory key held (`pg_locks`). It needs a
  new column or a new encoding: the `evidence TEXT` column
  (`sql/postgresql/schema/gc.sql:48`) is **no longer free** — it now carries a live row's
  place tokens (`place:v1;...`, `sql/sqlite/gc/intent/insert.sql:5,10-11`).
* **C2 (per-intent presence key).** Each intent takes a session advisory key on
  `(kind=4, op_id)` for its lifetime; the row exists ⇒ the key must be held; nobody holds it
  ⇒ the owner is gone. Requires a fourth key class, which §5.2 of the frozen spec does not
  have (spec `:629-639` fixes kinds 1/2/3).

* Correctness: fixes the real multi-host case (host gone, container gone, host rebooted) and
  is sound for exactly the reason `#776` is: the server is the authority, not the client's
  kernel view.
* Cost: schema/decision work (`#42` amendment for a new key class; for C1 a column plus a
  registration-time `pg_backend_pid()`/`pg_stat_activity` write, one extra round trip or one
  extra column on an already-running transaction). Plus a policy for the "live process, dead
  connection" case — although the exclusion model *already* treats that process as absent
  (its session keys are gone, spec §5.2 "Dead clients"), so C1 is consistent with it.
* Weakness: it changes the "prove dead" contract that the issue explicitly wants kept, and
  it is a larger change than the reported defect. It is the right **follow-up**, not the
  minimal fix.

### 5.5 Option D — operator-only (the shipped `store.repair_mount_holders`, no engine change)

The operator surface already exists (§3.3): `store.repair_mount_holders` with
`list`/`preview`/`settle`/`release`/`settle_legacy`/`audit` runs the same owner + place
judgement and the same `gc_mark_uncertain`/`gc_release_done` on one named `op`. The option
is to rely on it alone and change no engine behaviour.

* Correctness: no engine risk; but a human has *less* information than the process that could
  prove death, so this is a manual version of the same judgement, with the same limits
  (§4.3) plus human error.
* Cost: none — it is shipped and tested (`api/crates/layerfs-api/tests/calls/gc.rs:867`).
  It covers Branch-scope Mount/Init/Merge/Removal and project-scope Init/Merge/Removal, but
  not a store-scope compaction row or a branch-less project (§3.3); for those the runbook's
  "never edit `gc_intent` by hand" still has no shipped operator surface.
* Weakness: it does not fix the self-blocking loop. In a 3-host chaos run it means manual
  intervention per seed, and a Store can be wedged while nobody is watching. It is a good
  **complement** (and it is the only way to clear a row from a machine that will never
  return) but not a fix for #814.

### 5.6 Option E — lease/heartbeat expiry (rejected)

Refresh `updated_ms` while the owner lives and adopt rows older than a lease.

* Rejected: the design is explicit that liveness is evidence, not time (`gc-runbook.md`
  §2 item 1); a suspended VM, a long GC pause or a network partition would be adopted while alive,
  and the adopted removal could then retire a Branch a live mount is using. It also adds a
  heartbeat write to the mount hot path and needs a `#42` decision.

### 5.7 Comparison

| | A (sweep on failure) | A1 (sweep first) | B (commit-and-refuse) | C (presence evidence) | D (shipped operator call) | E (lease) |
| --- | --- | --- | --- | --- | --- | --- |
| Fixes the rollback loss | yes | yes | yes (except mark path) | yes | no | no |
| Clears cross-boot / foreign-ns rows | no (D for mount/init/merge/removal; a store-scope compaction row has no shipped clearer) | no | no | **yes** | yes (manual) | yes (unsafe) |
| Crash safety | bounded (§4.2) | bounded | best (one commit) | bounded | n/a | n/a |
| Fast-path cost | none | +1 tx per admission | none | small | none | +heartbeat |
| Spec amendment | none | none | none | yes (§5.2) | none | yes |
| Blast radius | `register_separately` + 3 removals + `settle_dead_tuple` + 6 `_locked` + 2 tuple deletes + `statements.rs` + `backend/sqlite/history.rs` + `internals.rs` + `backend/seam.rs` | one file + mark path | both session layers + contracts + mount message | schema/spec/`#776` area | API/CLI/docs (shipped) | schema + mount path |

---

## 6. 选定方案 + 验收

### 6.1 Chosen: Option A — the refusal persists its own adoption

Rationale: it removes the defect the issue names, keeps every invariant in §4.1, needs no
spec amendment, has no cost on the admitted path, and its independent sweep is the only
shape that can also be extended to the SQLite `mark_for_compaction` call site (whose
transaction may be rolled back by design). The patch itself deliberately leaves that site
alone because the loss there is a one-call delay on a local Store for the registering
process's own same-namespace row (§3.4); the PostgreSQL
compaction registration already goes through `gc_register`
(`backend/postgresql/compact/run.rs:314`), and an intent orphaned before its `gc_op` write
is adopted by the next registration's tx1 when its owner is provable and that registration
commits; a tx1 that rolls back leaves it to that call's sweep (§3.3). It does **not** claim
to fix cross-boot/foreign-namespace rows; that is Option C or
a manual `store.repair_mount_holders` run (§3.3), and the dossier states it in §8 so nobody
reads the fix as "two-host orphans are cleared automatically".

### 6.2 Shape of the change (no code written here)

In `engine/crates/layerfs-persistence/src/gc/admission/intents.rs` (and its `removal`
submodule):

1. Add a private sweep that runs the admission's own scan, judges it with the same
   `place.settleable`/`liveness` predicates, and applies the judged rows through a new tuple
   applier in its own write transaction, returning how many rows it released. The scan is
   the pair the call already has — the `(statement, params)` `admit` takes
   (`removal.rs:28,40,58`) or, for a registration, `conflicts_for`'s
   (`intents.rs:452-465,522-538`) — never a second
   derivation from the intent: `delete_stack`'s scan binds the stack record's name
   (`removal.rs:134-138`), which an unnamed `project_removal_from_id` intent
   (`history/gc_admission.rs:148-150`) does not carry, and the sweep must judge the rows
   the admission judged (§6.3 item 11). On PostgreSQL the scan is a locking
   read (`SELECT … FOR UPDATE`) so the rows it judges are the rows it holds (below). It must
   **build the thread view and pass it as `&mut PlaceView`**: the sweep's judge takes
   `place: &mut PlaceView` exactly as `settle_dead` does (`:395-401`), and the caller's own
   place fallback is only
   present when the view is `PlaceView::for_intent(intent)` (`place.rs:92-116`);
   `PlaceView::supplied()` (`place.rs:87-89`) drops that fallback. For a removal intent
   this is invisible (it records no place, so the constructors coincide); for a refused
   mount/init/merge it decides whether the call's own place proves the conflict dead
   (§6.3 item 2). Because `for_intent` also merges the thread-scoped view installed by
   control (`place.rs:32-38, 70-81`), the sweep must run on the same thread as the attempt
   (not a background task).
   On PostgreSQL the guarantee is a locking read (`SELECT ... FOR UPDATE` of the conflict
   set) **before** the sweep's applier judges, not a tuple CAS: a same-owner
   re-registration only has to change `updated_ms` (the UPSERT keeps `kind`/scope and
   rewrites the rest from the same intent, `insert.sql:12-22`) and `now_ms` is
   millisecond (`:92-98`), so a retry in
   the same millisecond writes a byte-identical row that a CAS would delete as "judged".
   With the lock, a retry that got there first is re-read and judged live, and one that
   arrives after the lock blocks and re-inserts after the sweep's delete commits. The shared
   SQLite conflict texts cannot carry `FOR UPDATE`. The sweep therefore resolves its **own**
   PostgreSQL key, never the call's: a statement *key* is resolved per backend at execution
   (`history/statement/transaction.rs:13`;
   `backend/postgresql/history/statements.rs:11-41`), and the pair the sweep is handed is the
   pair its own call's `admit`/`conflicts_for` ran — so the call's key is also what a
   removal marker's `settle_dead` resolves (`removal.rs:58`) and what the admitted path
   resolves for a registration of that scope (`intents.rs:532`). Overriding it with
   `FOR UPDATE` and `ORDER BY` would order the removal marker's own deletes too (and lock
   rows on the admitted path); the marker must keep its unordered heap-first delete or the
   §6.3 item 8(b) cycle cannot be built. Map the pair's key to a PG-only sibling —
   `gc_intent_{ops,all}_{branch,project,store}_locked` (`gc_intent_all_project_locked`, …;
   the `ops_*` family is needed because 8(a)'s two sweeps carry
   `ops_branch`/`ops_project`) — and `statements.rs` maps each `_locked` key to the same
   WHERE/parameters plus `FOR UPDATE` and `ORDER BY op_id`. The shipped
   `all_branch`/`all_project`/`ops_*` texts stay as they are (no `ORDER BY`, no `FOR UPDATE`),
   and SQLite keeps the plain key: its single writer needs neither.
   `ORDER BY op_id` is a pin on the sweep's own `_locked` statement, not a difference
   between the two conflict texts: `ops_branch` and `ops_project` are both plain scans of the
   one `gc_intent` heap, so without `ORDER BY` they read the same heap order (the fixture
   reverses insertion order, not any plan) and serialise on the same first row. Nothing in
   the fixture makes their plans differ, so §6.3 item 8(a) pins the text, not a behaviour. A
   removal marker's `settle_dead` deletes the shared dead rows in its own unordered order
   (`removal.rs:56-62`), so a sweep ordered by `op_id` can form a cycle with it over two or
   more dead rows (§6.3 item 8(b)). (A concurrent
   `register_in` retry is not a source of a different-order cycle: in the only set where its
   own op row I can coexist with a dead non-mount row R, R is a Merge into another Branch
   and the retry prunes it (`conflicts_for`, `gc/admission/intents.rs:457-462`), so its
   `settle_dead` never deletes R.) PostgreSQL maps
   `40P01` to `Busy` (`backend/postgresql/session/rows.rs:32-35`): the sweep must still
   return the original refusal and the concurrent live registration may see `Busy` and
   retry (the dead rows stay for the next refused call — §8 item 3). A general
   serialisation would need one GC lock every registration and every sweep takes; the lane
   is not it, because it excludes `Mode::Admit` mount admissions (§6.2.5). Keep the tuple
   CAS, compare-and-set on `(op_id, owner_runtime, owner_boot, evidence, updated_ms)` with a
   row-count check, as the second belt (and on SQLite as the belt behind the scan-time
   `settleable` judgement, whose single writer forbids an interleaving between that scan and
   the delete). **Neither member is obtainable from the shipped scan**: all six
   `sql/sqlite/gc/intent_scope/*.sql` and `list.sql`/`list_machine.sql` project exactly
   fifteen columns, `updated_ms` appears only in `list.sql`'s `ORDER BY` (`:7`), `intent_row`
   (`:152-185`, "fifteen columns") throws the raw `evidence` text away after `place_tokens`
   parses it (`bindings.rs:77-104`; that parse is lossy, so the raw text cannot be rebuilt
   from the tokens), and `GcIntent` has no field for either
   (`core/crates/layerfs-history/src/admission/intent.rs:69-112`).
   The sweep therefore gets a **per-backend scan**, not a wider `intent_row`: on PostgreSQL
   the `_locked` text lists the plain text's fifteen columns with `updated_ms` **appended as
   the sixteenth (last) column**, and on SQLite the plain text stays fifteen columns (its
   tuple has no `updated_ms`, below). The decode is `intent_row(row)` over those fifteen plus
   a raw read of `evidence` at column 14 — and, on PostgreSQL only, `updated_ms` at column
   15 — so there is **one** parser and no hand copy to drift; `GcIntent`, `intent_row` and
   the shipped texts stay as they are.
   On PostgreSQL that scan is the `_locked` text (the plain text's `WHERE`/parameters, the
   same fifteen columns with `updated_ms` appended last, `FOR UPDATE`, `ORDER BY
   op_id`); on SQLite it is the plain key's fifteen columns, and its tuple is
   `(op_id, owner_runtime, owner_boot, evidence)` without `updated_ms` — justified only
   because the sweep's scan and delete are one write transaction under the single writer, so
   no row can change between them, and a retry that landed after tx1 is in the scan and is
   judged live there. The alternative — add `updated_ms` to all eight intent queries, decode
   it in `intent_row` and extend the cross-crate `GcIntent` — costs a core-crate API change
   and touches every intent query, for a member only the sweep needs; §5.1 records the
   choice. The existing `release_in` (`:773-776`) deletes by `op_id` alone
   (`sql/sqlite/gc/intent/release.sql:3`), so the tuple-conditioned `DELETE` is a second new
   statement and key, `gc_intent_release_tuple`, with one text per backend and a distinct
   applier, `settle_dead_tuple`. The applier is **not** `settle_dead`: `settle_dead`
   (`:395-412`) deletes only through `release_in`, the `op_id`-only `RELEASE`, over a
   `GcIntent` that carries neither `updated_ms` nor the raw `evidence`, and `release_in`
   discards `tx.execute`'s row count (`:405`), so a sweep built on it would keep the very
   `op_id` delete §4.1 rejects. Add
   `settle_dead_tuple(tx, row: &SweepRow) -> HistoryResult<usize>`: `SweepRow` holds the
   decoded `GcIntent`, the raw `evidence: Option<String>` (`None` binds NULL) and
   `updated_ms: Option<i64>` (`None` on SQLite, whose tuple has four members); it issues the
   tuple `DELETE` with that row's tuple and returns `tx.execute`'s row count (0 = the row
   changed, keep it; 1 = released). Because `Transaction::execute` is
   `self.query(key, params).map(|rows| rows.len())`
   (`history/statement/transaction.rs:18-20`), that count is the number of rows the
   statement *returns*, not the number it changes, so the tuple `DELETE` must end
   `RETURNING op_id`: without it the delete still removes the row and reports 0 for every
   release. `settle_dead` and `release_in` stay for the
   shipped callers `register_in` (`:532`) and `admit` (`removal.rs:56`); the sweep never
   calls them. A zero-row delete is "the row changed, keep it", never "released".

   **Drift is the benign face of that zero row — write it in the comment.** Not every tuple
   miss is a retry. Any later write of the same `op_id` moves `updated_ms`: the UPSERT
   refreshes it on a re-registration (`insert.sql:22`), an operator settle rewrites it with
   `evidence` (`release_done.sql:14`), and `gc_mark_uncertain` rewrites it with
   `state`/`uncertain` (`uncertain.sql:2`) — the last two also fail the delete's own
   `state <> 'done' AND uncertain = 0` / `NOT uncertain` guard. A benign,
   liveness-preserving stamp bump (an audit rewrite, a future touch path, a test's
   stamp-only `UPDATE`) therefore yields a 0-row delete: **0 released, row left for a later
   attempt**, never a wrong delete. That is the safe direction, and the reason the tuple
   stays as it is — five members, no DDL, `intent_row` still fifteen columns — but the
   comment on `settle_dead_tuple` must say it, so a 0 count is read as "changed (drift
   included), keep it" and not as "nothing was dead". `5/sweep_drift_pg` (§6.3 item 5) pins
   the drift half: a stamp-only bump between the scan and the stale apply is 0 released and
   the row survives.

   The two texts are not copies of each other and are pinned separately (§6.3 8a): SQLite
   uses `IS` and the four-member tuple without `updated_ms` (4 bind parameters), with
   `AND state <> 'done' AND uncertain = 0` (`uncertain` is `INTEGER`,
   `sql/sqlite/schema/gc.sql:50`); PostgreSQL uses `IS NOT DISTINCT FROM` and the
   five-member tuple including `updated_ms` (5 bind parameters), with
   `AND state <> 'done' AND NOT uncertain` (`uncertain` is `BOOLEAN`,
   `sql/postgresql/schema/gc.sql:43`), because a PG text carrying `uncertain = 0` fails to
   prepare (`boolean = integer`) and a shared text cannot bind both arities. Both end
   `RETURNING op_id` — the shipped counted-write convention
   (`sql/sqlite/gc/intent/release.sql:3`, `insert.sql:24`,
   `history/paths/advance_epoch.sql:1`) and the only way `tx.execute` reports a released
   row — and both are handed to the sweep alongside its scan in §6.2 item 2.

   The tuple must compare NULLs: `owner_runtime`, `owner_boot` and `evidence` are nullable
   (`sql/sqlite/schema/gc.sql:47-48,55`), so use `IS NOT DISTINCT FROM` (SQLite `IS`) for
   every member — and bind `evidence: None` as NULL on both backends, which a plain
   `String` cannot do; `=` would match no row for a mount with no place tokens
   (`bindings.rs:63-72`) or a legacy row with no owner tokens (§4.3), and the whole sweep
   would release nothing. Keep the guard on the delete, per backend (`uncertain = 0` on
   SQLite, `NOT uncertain` on PostgreSQL): `gc_mark_uncertain`
   (`sql/sqlite/gc/intent/uncertain.sql:2`) rewrites `state`,
   `uncertain` and `updated_ms`, and a same-millisecond mark leaves the stamp equal, so the
   two columns are the only guard against deleting a row an operator just settled.
   The released count is the sum of `settle_dead_tuple`'s row counts, so no second scan and
   no signature change to `settle_dead` (its `Vec<GcIntent>` return is the **kept** set, not
   a count, and `release_in` discards the row count); the failure path does not skip tx2 on
   the count — §6.2.5. The sweep applies `settleable` before it calls the applier, which is where
   "provably dead and not uncertain" lives (`place.rs:210-218`). The sweep re-reads the
   conflict set and deletes only the tuple it just judged — it must never delete a
   captured `op_id` list (§4.1).
2. Call it on the failure path, in the sweep's own transaction (`provider.write` on SQLite;
   on PostgreSQL `session.run_turn(Mode::Admit, ...)`, whose body takes the locking read
   before it judges; §6.2.5):
   * `register_separately` (`intents.rs:951-996`): on PostgreSQL, after `run_turn` returns
     `Err` (`:984-994`) and before `session_unlock(&keys, ...)` (`:991-992`); on SQLite,
     after the `provider.write(...)` at `:956` returns `Err` (its transaction has rolled
     back and the writer admission is free). The keys are a cheap extra exclusion here,
     not the guard: shared keys do not exclude a same-kind retry, and the removal wrapper
     below is keyless only for `project.hide_path` (§4.1). The registration sweep is
     gated on the admission having run as well: `register_in` gains an `admit_ran`
     out-flag (or returns a distinct validation outcome) set only after
     `validate_scope`, and `register_separately` sweeps only when it is true, so a
     `validate_scope` refusal settles nothing (item 3's "do not sweep a
     `validate_mount` failure" was prose with no mechanism). Return the original error
     unless the sweep reports `Unknown`/`Stale`, which means the session broke and §8
     item 3 escalates it; a row-lock `Busy` from the sweep's locking read, including a
     `40P01` deadlock (§6.2.1), is a deferral, so report the original refusal. §6.3
     item 8(b) is the test that separates the two when the refusal carries one: the
     original `Unresolved` carries the row's `op`/`phase`, while a leaked sweep `Busy`
     carries the empty detail (`lookup.rs:53,71`).
   * `remove_branch` / `delete_stack` / `remove_path` (`gc/admission/removal.rs:71-242`):
     wrap the whole marker transaction — run `provider.write(...)`; if it returns `Err`,
     run the sweep with the `(statement, params)` that call's `admit` ran (`params`
     unchanged; the key maps to its `_locked` sibling, §6.2 item 1), then return the
     original error. **Every wrapper carries an `admit_ran` flag and the sweep is gated on
     it; `Err` alone is not the gate.** `remove_branch` and `remove_path` build the pair
     inline (`:88-95`, `:168-175`) only after their pre-admission reads: `branch::branch`
     (`:79`) and `layer_stack` (`:157-158`). Those reads can refuse `Missing(Branch)` /
     `Missing(LayerStack)` before `admit` is called, and `remove_branch`'s Branch read has
     no slot at all; a sweep on "any `Err`" would therefore run with no admission pair.
     Set `admit_ran` only after the read passes and the pair is stored in an outer
     `Option`; `delete_stack` reads the stack record inside its transaction, fills an outer
     `Option` slot with `(ALL_PROJECT, params![stack, Some(record.name), op])` and sets
     `admit_ran` when the slot is filled, instead of letting a re-derived scan bind
     `intent.project` (NULL for the shipped intent). The slot is filled only after
     `stack_deleted_ms`/`layer_stack` succeed (`removal.rs:107-120`), so the closure can
     return early — `Retired`/`Absent` from `stack_deleted_ms`/`layer_stack`, or their
     `?` — with the slot `None` and `admit_ran` false. In that case the sweep does not run
     and the call settles nothing: no `settle_dead` adoption exists to persist, and
     re-deriving the pair is exactly what this item forbids. The sweep runs only when
     `admit_ran`, i.e. when `admit` or a marker write after it returned `Err`. The marker
     transaction's own keys are transaction-scoped and already released, but they are not
     the sweep's protection: for `branch.remove`/`project.delete` the call's own intent was
     registered before the marker and is released only after it
     (`history/branch_remove.rs:37,62,65`, `data/project/delete/run.rs:596,621,639`), and
     a successful registration keeps that op's session keys held (`intents.rs:977`), so
     the call's Store/project/scope keys still exclude a competing *registration* during
     the marker and the sweep (§7.2). `project.hide_path` has no own intent and is the one
     keyless removal. The sweep's protection against a retry that reappears after its scan
     is the PostgreSQL `SELECT … FOR UPDATE` locking scan and the tuple-conditioned delete
     (§4.1, §6.2.1): a retry that lands before the scan is re-read and judged live, one
     that lands after the lock waits and re-inserts after the delete commits, and the tuple
     check keeps a row whose owner or millisecond changed. I9 is the pair rule, not this
     gate and not this protection. On SQLite this restores the adoptions `admit()`'s
     `settle_dead` (`:56-62`) made inside the
     rolled-back marker transaction, including a marker write that fails after a
     successful `admit()`: delete the stack's `project_epoch` row and `remove_path` writes
     `path_removed` at `:218` before `paths_advance_epoch` refuses at `:229-233`
     (`mark_branch_removed`/`mark_stack_deleted` refuse at their own epoch bump after
     `admit`), the fixture 7(c) pins. On PostgreSQL it adopts what the pre-scan (`:33-53`)
     left behind; there the epoch is bumped *before* `paths::mark` (`:212` vs `:218`) and
     `epoch_hold` (`intents.rs:758-770`) refuses inside `admit` when the epoch row is
     missing, so no PostgreSQL refusal is reachable after a marker write — the whole-marker
     wrap is pinned on SQLite only.
3. Do **not** sweep in `register()` (`:934-935`) or in `register_mount` (`mount.rs:36-46`):
   both see the error only after `register_separately`/`one_message` released the keys
   (`intents.rs:991-992`, `mount.rs:135-137`). Do not sweep on `one_message`'s
   `Admission::Refused` branch (`mount.rs:140`): the message never deletes, so there is
   nothing to persist. Do not sweep a `validate_scope` failure (the old
   `validate_mount`, now generalized to the Branch-scope check): it runs first
   (`:528`) and nothing was settled. This is why the registration gate in item 2 is an
   explicit `admit_ran` flag, not an inference from the error: `register_in` must report
   whether it reached `settle_dead`, and `register_separately` must sweep only then.
4. Leave `owner_dead`, `settleable`, `classify`, `settle_dead`/`release_in`, the `INSERT`,
   the marker writes and `admit()`'s PostgreSQL pre-scan untouched; tx1's `op_id`-only
   delete window is pre-existing and out of scope (§4.1, §6.4, §8 item 10). Do
   not touch `mark_for_compaction` (`gc/mark/objects.rs:289-322`): its SQLite
   registration is inside `run_decided`, whose transaction is deliberately aborted for a
   `none` decision, so the one-call loss of §3.4
   stays for the same-namespace row the local process registers; extending the sweep there
   is open question §8.9.
5. Cost and the `Mode::Admit` comment: the sweep is the same write class as the admission —
   `Mode::Admit` (`backend/postgresql/session/transaction.rs:43-48`), which "writes only
   `gc_intent`" and never takes the lane (arm `:484` → `publish_begin()`,
   `backend/postgresql/session/profile.rs:86-93`; `Mode::Write` is `:479`). The mode has no
   verb allowlist — it selects the `BEGIN` batch, not a statement class — so the sweep's
   `DELETE` from `gc_intent` is legal in it and no backend change is needed. The comment
   (`:43-47`) should name the sweep as the class's second member, say that the member
   deletes `gc_intent` rows, and *not* reuse "its conflicts are excluded by the advisory
   keys taken before it": that is true of the mount admission, not of the sweep. A
   mount/init/merge holds only *shared* keys, so a same-kind retry is not excluded;
   `project.hide_path` holds no key at all; `branch.remove` keeps the project key shared
   and takes only its Branch key exclusively. The sweep's exclusion is the row lock
   (`SELECT … FOR UPDATE`) and the tuple (§4.1, §6.2.1). It therefore adds one short
   `BEGIN`/`COMMIT` (`publish_begin` still sets `lock_timeout`) but **no** `store_lane`
   acquisition, so a refused mount does not queue behind a publication or compaction and
   cannot fail with a lane `Busy`; an admitted mount still pays nothing. The sweep is not
   gated on its released count: a purely-live refusal still pays that one short transaction,
   which is what §6.3 item 7 pins. A row-lock `Busy` from the sweep's locking read (a
   `lock_timeout` or a `40P01` deadlock, §6.2.1) is a deferral, not a success: report the
   original refusal (§8 item 3).

Size: roughly 130–190 production lines across `gc/admission/intents.rs` (the sweep,
`settle_dead_tuple`, the per-backend scan that reuses `intent_row` plus two raw cells, the
`_locked` key mapping), its `removal` submodule (three sweep call sites and the
`delete_stack` slot), `backend/postgresql/history/statements.rs` and
`backend/sqlite/history.rs` (the key arms, including the SQLite `release_tuple` arm),
`internals.rs` (the test seam and its public carrier mirror) and `backend/seam.rs` (the
`pub(crate)` `Param`/`Value` conversion the mirror reads), plus eight SQL texts: six
`*_locked` scans and two `release_tuple` deletes. No new error variant, no schema or wire
change, and no change to `GcIntent` or to the shipped `all_*`/`ops_*` texts.

### 6.2.6 The detached-Branch premise (§6.3 item 11)

`all_project.sql`'s branch arm is `project = $2 OR scope_id IN (SELECT
branch_id FROM branch WHERE layer_stack_id = $1)`. The pair rule is
load-bearing only for a Branch-scope `gc_intent` whose `branch` row is gone
(the `project = $2` disjunct is the only one that reaches it). No schema
constraint enforces the premise (`gc_intent` has no FK to `branch`). The v4
text rested on a lemma about Branch-delete paths alone; that lemma is false:
the detached row is writer-reachable through the registration race below.

**The race (fix A's target).** `branch.remove` reads the Branch
(`history/branch_remove.rs:29`), then registers its Branch-scope Removal
intent (`:37`). A concurrent `project.delete` can commit
`layer_stack_retired` between those two steps (it releases its own project
key at `:621-637`). The filtered `branch/by_name.sql` and `branch/by_id.sql`
then hide the Branch because its stack is retired, so `gc_remove_branch`
returns `Missing(Branch)` (`removal.rs:79`) before `admit`; a crash before
the caller's `release_or_mark` leaves the registered intent behind. On
PostgreSQL compaction then deletes the `branch` row
(`backend/postgresql/compact/cleanup.rs:511-512`) but only
compaction-kind intent rows (`:738-740`), so the Branch-scope intent
survives with its `branch` row gone. After compaction frees the LayerStack
name (`stack/name_taken.sql` joins only `layer_stack`), a same-name new
project's refused `delete_stack` reaches that dead intent only through
`project = $2` (its own intent may be unnamed, so the pair's `$2` is NULL).
That is a writer-reachable detached row, and the v4 lemma was wrong on
PostgreSQL.

**Fix A (chosen).** `register_in` runs a generalized `validate_scope` before
`settle_dead`:

* `Store` scope: no record check (unchanged).
* `Project` scope: only a Mount requires the stack row (unchanged, so
  `project.delete`'s own retry on a retired stack still returns
  `Retired`/`Absent`; validating it would break that shipped path).
* `Branch` scope: `branch::branch` (the filtered lookup) and then
  `layerstack::layer_stack(record.stack)` must both be live. A missing or
  retired Branch (the filter also hides a Branch whose stack carries
  `layer_stack_retired`) refuses `Missing(Branch)`; a visible Branch whose
  stack row is physically absent refuses `Missing(LayerStack)`. The refusal
  is inside the registration transaction, before any scan, settle or insert.
  The only other `validate_mount` caller is `mount::separately_refuses`
  (`gc/admission/mount.rs:154`), which updates with the rename; it is a Mount
  path and its result is unchanged.

This closes the race for four reasons, none of which relies on the Branch
row surviving until compaction:

1. The registration holds the project key shared (Branch-scope removal) and
   the Branch key exclusive (`advisory_keys`); `project.delete` takes the
   project key exclusively for both its own registration and its marker
   (`admission::admit`, `lock_scope(2, stack, false)`). The two cannot
   interleave between the validation and the registration commit: if
   `project.delete` committed first, the validation sees the retired stack
   and refuses; if the registration committed first, `project.delete` cannot
   write the marker until the registration's session keys are released.
   SQLite's single writer gives the same exclusion.
2. A crashed Branch-scope intent is still visible through `all_project`'s
   Branch subquery while the Branch row exists, so `project.delete`'s own
   registration meets it before the marker: a dead owner is settled by
   `settle_dead`, a live owner refuses `Busy`, an uncertain one
   `Unresolved`. No marker commits with a live Branch-scope intent in the
   stack.
3. Only compaction removes `branch` rows (`delete_stack_batch`,
   `backend/postgresql/compact/cleanup.rs:445`, branch `DELETE` `:511-512`,
   run at `:729-731`; the SQLite rebuild copies only `kept_node` Branches,
   `backend/sqlite/compact/build.rs:218-219`). `remove_layerstack` is not
   this path: its trait default is `Unsupported`
   (`core/crates/layerfs-history/src/catalog/contract.rs:545`), and its
   persistence override (`history/catalog.rs:268`) is called only by tests.
   Compaction takes the Store key exclusively (`store_advisory_key`), so a
   live Branch-scope intent (Store key shared) excludes it; a dead one is
   settled by compaction's own `all_store` registration. The GC prune's
   `kept_node` closure retains a Branch with no own or stack marker while its
   stack is live; once the stack is retired, the project.delete registration
   above has already settled the intent.
4. Therefore no writer-reachable store contains a Branch-scope intent whose
   `branch` row is gone; the slot's named pair and a re-derived NULL pair
   agree on every writer-reachable row. The pair rule is still required
   defense-in-depth (a future path that removes such a Branch would drop the
   intent without it), and the `gc_intent`-to-`branch` FK gap remains a code
   invariant, not a schema one.

**No shipped caller breaks.** `branch.remove` is the only production caller
that registers a Branch-scope intent
(`store-service/src/history/branch_remove.rs::remove`), and it has just read
that Branch by name, so the Branch and its stack are live at registration; a
Branch retired between the read and the registration is exactly the race this
fix refuses. Every other `gc_register` caller is Project or Store scope
(`layerfs-project/src/import/run.rs`, `gc_admission::SharedIntent::begin`,
`control/.../project/delete/run.rs`, `store-service/src/history/project_delete.rs`,
`backend/postgresql/compact/run.rs`). Persistence/store-service tests that
construct Branch-scope intents without a live Branch must create the Branch
row (or use a Project-scope intent); that is a fixture change, not a shipped
caller change.

**Model.** The explicit-state model v5
(`docs/issues/2.0-mine/formal/814/`) encodes fix A as obligation **I10**:
case 59 refuses the Branch-scope registration (`A:validate-refuse`,
`Missing(Branch)`) and leaves no intent; case 60 skips the validation and
inserts the detached row, which I10 rejects. The old detached-row fixtures
(23/24/41–43) are writer-unreachable under the fix and reachable only in the
mutant. The `admit_ran` gate is I5 (cases 23/24/61–64) and I9 stays the pair
rule (42/43/24, including the new no-admission mutants 62/64). A retry that
reappears after the scan is kept by the `FOR UPDATE` lock and the tuple, not
by I9 (65–67). §6.3 item 11 carries the writer-reachable race fixture,
which asserts the detached row is **absent**.

### 6.3 Acceptance

Deterministic, in order of value:

1. **SQLite unit — the red test** (`tests/gc/admission.rs`):
   `a_refused_admission_keeps_the_adoption_it_made`. Dead same-boot owner row
   (`dead_mount`, `:453`) + foreign namespace row (`placed_mount`, `:552`),
   `gc_remove_branch` → `MountsActive` with exactly one holder; after the refusal
   `gc_intents(Branch)` is `[the foreign row]` (today it is both rows). Also assert the
   foreign row is still reported with its `sandbox`/`machine` (the holder report must not
   degrade). The dead fixture has no `.authorized()`, so its `evidence` column is NULL
   (`bindings.rs:63-72`): read it raw and assert NULL before the call (precedent
   `an_intent_round_trips_its_place_authority`, `:420-433`), so this case pins the NULL
   match and a fixture that later gains place tokens cannot silently weaken it. Fails
   today, passes after.
2. **SQLite unit — place-proven row, through a refused mount.** Mirroring
   `a_newer_machine_incarnation_settles_the_older_mount_at_removal`
   (`tests/gc/admission.rs:824`) / `:893` does **not** prove the constructor: those tests
   drive a *removal*, whose intent records no place
   (`history/gc_admission.rs:116-130`), so `supplied()` and `for_intent(intent)` are the
   same view and both pass. Prove it through a refused **mount** whose own place is the
   fallback, with no supplied view: register a stale project-scope Init row placed at
   `(machine, inc1)` and **not** `.owned()` — so its `owner_runtime`/`owner_boot` are NULL
   and the case also pins the second nullable comparison — and a second, foreign-namespace
   project-scope Init row that causes the refusal, then register the mount intent at
   `(machine, inc2)`. With `for_intent` the
   mount's own place proves the stale row dead and it is settled; with `supplied()` the
   stale row survives. The refusal is `Busy` on the foreign Init either way (an Init is not
   a mount holder, `classify`, `intents.rs:419-441`), so assert **after the refusal** that
   only the foreign row remains — that is what distinguishes the constructors. A
   retired-Sandbox tombstone variant (`tests/gc/place_view.rs:97`) covers the third
   evidence kind.
3. **PostgreSQL unit — the PG-permanent path** (`tests/postgresql_gc/fence.rs`):
   register the same-boot dead row and a valid non-zero foreign-boot row on **throwaway
   sessions**, close them (dropping the handles releases their session keys), then
   `gc_register(&branch_removal_intent)` on a fresh session, a Branch-scope removal intent
   (`history/gc_admission.rs:116-130`). The removal intent takes the Branch key
   *exclusive* (`advisory_keys`, `intents.rs:584`), so if the row-owner sessions are
   still open, `session_lock` refuses with both rows as holders
   (`advisory.rs:58-137,142-190`) and `run_turn`/`register_in` never runs: no settle, dead
   row survives. With them closed, the refusal must come from `register_in`, with the
   foreign row the **only** holder (assert `state.holders.len() == 1` and its `op`), and
   the dead row gone after the refusal. Do **not** drive this through `gc_remove_branch`:
   its PG pre-scan refuses before any settle (`removal.rs:33-53`), so it cannot lose an
   adoption in the marker transaction (the marker is never reached). This is the assertion
   that would have caught the defect on the backend where it is permanent, and it must be
   recorded as NOT_RUN when `LAYERFS_TEST_POSTGRES_URL` is unset — the server-absent
   class, a gap, not a pass (§4.4), named per case in the §4.4 sink rather than left in a
   captured test log. The foreign row must use a real boot id, not `boot:0` (§1.5), and
   the dead row needs this boot and this PID namespace
   (`dead_runtime`/`dead_boot` in `tests/gc/admission.rs:442-459`) with no `.authorized()`, so
   its `evidence` is NULL: assert the raw column is NULL as in item 1, or the PG case misses
   the NULL match too.
4. **After-refusal invariants**: a refused call leaves no row for its own `op_id` (I1), no
   `branch_retired`/`layer_stack_retired`/`path_removed` row (I2), an unchanged
   `project_epoch` (I4). Assert I1 in every listed refusal on both backends, and I2/I4 in
   the SQLite removal cases — I2 in items 1, 7(b) (`7/hide_path_delete_sqlite`), 7(c) and
   11, and I4 in the
   same set: every SQLite removal wrapper bumps `project_epoch` on its marker path.
   `mark_branch_removed` bumps it *before* its insert (`history/graph/removal.rs:55-58`),
   `mark_stack_deleted` does the same (`history/graph/layerstack.rs:154-159`), and
   `remove_path` bumps it after `paths::mark` (`gc/admission/removal.rs:229-233`); the
   shipped `a_missing_epoch_row_is_conflict_and_release_is_idempotent`
   (`tests/gc/admission.rs:352-392`) drives both `gc_remove_branch` and `gc_delete_stack`
   to `Conflict("project epoch")` from those bumps. The refusals in items 1, 7(b) and 11
   are raised inside `admit()` (`removal.rs:63-65`), before any marker write, so I2 there
   holds for any implementation; the listed case where a marker write is reached and then
   refused is 7(c) (`7/path_epoch_conflict`: `paths::mark` writes `path_removed` at `:218`,
   then `paths_advance_epoch` returns 0 at `:229-232`), so 7(c) is the only listed I2
   assertion that can fail, and it also asserts the deleted `project_epoch` row is not
   recreated (I4). `7/epoch_conflict_removals` cannot fail I2: both wrappers bump the
   epoch *before* their `branch_retired`/`layer_stack_retired` insert
   (`history/graph/removal.rs:55-58`, `graph/layerstack.rs:154-159`), so a missing epoch
   row refuses before any marker is written and the assertion is tautological there.
   Report the halves under their own ids (`4/invariants_sqlite`,
   `4/invariants_pg`); the PostgreSQL half is asserted inside `3/pg_permanent`, so its
   NOT_RUN must print `4/invariants_pg` too, or item 4's PG half would be counted nowhere.
   That half is **I1 only**: `3/pg_permanent` is a `gc_register` refusal, which writes no
   marker and no `project_epoch`, so I2/I4 are tautological there; and no listed
   PostgreSQL refusal has a marker or a persisted epoch bump to assert absent, because the
   PG epoch bump precedes `paths::mark` (`gc/admission/removal.rs:212` vs `:218`) and
   `epoch_hold` (`intents.rs:758-770`) refuses *inside* `admit` when the epoch row is
   missing — the post-`admit()` refusal is SQLite's second bump after the marker
   (`:229-233`), which 7(c) exercises.
   I3 (`kept_node`) is **dropped** from this list even though item 12 adds the compact
   registration: `kept_node` is written by the compaction mark
   (`sql/postgresql/gc/kept_node_mark.sql:49`), which a refused *registration* never
   reaches, so asserting it there would hold for a wrong implementation too.
5. **Sweep re-verify / retry or operator settle during the sweep**: expose the sweep's scan —
   the statement it hands `tx.query` and the params it binds, the `intent_row`-decoded
   `GcIntent`, the two raw cells (`evidence` col 14 and, on PostgreSQL, `updated_ms` col 15),
   and its `settle_dead_tuple` apply (the tuple it binds and the row count it returns)
   through `internals.rs` (precedent
   `internals::register_separately`,
   `:212`) — a `#[cfg(test)]` hook in `src/` is refused by the boundary guard
   (`internals.rs:1-4`) and a provider decorator cannot pause between tx1 and tx2. The
   carrier must be **public**: `Param` is `pub(crate)` (`backend/seam.rs:285`) inside the
   private `mod backend` (`src/lib.rs:6`), so a `pub fn` returning the bound `Vec<Param>`
   trips `private_interfaces` under the lane's `clippy … -D warnings`
   (`.github/workflows/ci.yml:83`), and a `pub use` of it from `internals.rs` is E0365.
   The seam therefore returns an owned mirror built inside `internals.rs` —
   `SweepScan` (the statement key as `&'static str`, the exact resolved text
   `statements::statement` returns for that key — also a `&'static str`, so 8(a) can pin
   the shipped ORDER BY/FOR UPDATE text by identity — the bound values as a `pub enum
   SweepParam` mirroring `Param`'s five variants, and the two raw cells) and
   `SweepCandidate` (`op_id`, the owner tokens, `evidence: Option<String>`,
   `updated_ms: Option<i64>`, and the `intent_row`-decoded `GcIntent`) — while `Param`,
   `Value`/`Record`, `SweepRow` and `statements::statement` stay crate-internal. A public
   `internals::apply_sweep_candidate(history: &crate::HistoryProvider, candidate: &SweepCandidate) ->
   layerfs_history::HistoryResult<usize>` rebuilds the crate-internal `SweepRow` and runs
   `settle_dead_tuple` in its own write transaction, so the test applies a captured
   candidate through it. `internals.rs:117` (`pub struct UnitTurn`) is the precedent for a
   public wrapper over a private session type, and `#![deny(missing_docs)]`
   (`src/lib.rs:4`) makes every field and every `SweepParam` variant documented (the lint
   covers variants too). A two-phase callback (`sweep_paused(history, |scan| …)`) keeps
   the same rule: what the closure receives is the mirror, never `Param`. The test
   scans a dead **mount** row with a removal intent and keeps its candidate tuple,
   re-registers **that scanned `op_id`** as a live mount (the retry's
   `INSERT ... ON CONFLICT(op_id) DO UPDATE`), then applies the stale candidate list: a
   sweep that deletes the captured `op_id` list deletes the live retry; a sweep that
   re-checks the tuple keeps it. A *fresh* `op_id` is useless here — it would never have
   been in the scanned list, so the old design would pass too. The dead row must carry the
   **real retry's boot suffix**, `boot:<this>:op:<hex16(op)>` (`owner_tokens` in
   `history/gc_admission.rs:242-243`), not `dead_mount`'s `boot:<this>:ws:<tag>`
   (`tests/gc/admission.rs:453-464`): with the current fixture the retry changes
   `owner_boot` itself, so a CAS that checks only `op_id` and `owner_boot` matches nothing
   and the test passes for a two-field tuple.
   With the real suffix the retry keeps `op_id` *and* `owner_boot`, and moves
   `owner_runtime` (the fixture's dead pid against this process), `evidence` when the
   retry carries place tokens, and `updated_ms` (a later stamp). Because more than one
   member moves, no single omission is detectable: a CAS that drops any one of them still
   matches nothing, so the case rejects only a tuple blind beyond `op_id`+`owner_boot` — it
   does not pin `owner_runtime`, `evidence` or `updated_ms` individually.
   Assert the zero-row delete path: the live retry survives and the sweep
   reports zero released. A second half scans the same dead row, lets `gc_mark_uncertain`
   (`sql/sqlite/gc/intent/uncertain.sql:2`) rewrite it, then applies the stale candidate:
   the row survives (`state = 'uncertain'`, `uncertain = 1`) and the sweep reports zero
   released — a tuple without `state`/`uncertain` deletes it whenever the mark lands in the
   same millisecond as the row's last write, which is what a retry followed by a settle
   produces. An `uncertain` row also survives a refusal (it is reported `Unresolved`). On
   PostgreSQL, where the sweep runs under `READ COMMITTED` without a key that excludes a
   same-kind retry, this is the executable form of §4.1's cross-owner race: the retry's
   `owner_runtime` differs, so the tuple CAS catches it. The `5/sweep_retry_*` case also
   asserts the non-zero direction: register a fresh dead mount row, scan it, and apply its
   captured tuple to the unchanged row — **exactly one released**, and the row gone. That
   is the only non-zero count in the set: a tuple `DELETE` with no `RETURNING op_id`
   deletes correctly (item 1's presence assertion still passes) yet reports 0, so
   `:1462`'s "one released" and §6.2 item 1's sum go silently to zero, and the two zero-row
   halves above would pass either way.
   The same-owner, same-millisecond case is **not constructible** with a real retry, and
   this dossier does not claim one: `register_in` writes `updated_ms = now_ms()`
   (`intents.rs:92-98`; `insert.sql:10,22`), so a second registration stamps a later
   millisecond and its row is never byte-identical to the scanned one (two DB round trips
   cannot be pinned to one millisecond). A tuple-only sweep would then either match nothing
   — zero released, so the case fails on the count, not on the hazard — or need the test to
   rewrite `updated_ms` through the admin connection, which is a synthetic row, not a
   retry. Drop the case: the row lock is argued in §4.1 and §6.2.1 but **untested** here.
   The two halves above stay: the real boot suffix rejects a tuple blind beyond
   `op_id`+`owner_boot`, and the uncertain mark pins `state`/`uncertain`; `updated_ms` — the
   member that makes §4.1's same-millisecond row byte-identical — is pinned by no listed
   *retry* case on either backend, and this dossier does not claim one. What covers the
   retry is the
   PostgreSQL `SELECT … FOR UPDATE` before judging (a retry that arrives first is re-read as
   live, one that arrives after blocks) and SQLite's single writer (no interleaving window);
   the row a test would have to rewrite through the admin connection is a synthetic
   tuple-member case, not a retry. The seam still proves the capture-and-re-check over one
   row; it is not the two-sweep or deadlock case — item 8 is.

   **Drift half — `5/sweep_drift_pg`** (server; NOT_RUN without
   `LAYERFS_TEST_POSTGRES_URL`, the §4.4 class). There is no SQLite half: its tuple is four
   members without `updated_ms` (§6.2 item 1), so a stamp change is not in its compare and
   the row is still released. Through the same seam: scan a dead mount row, bump only
   `updated_ms` from the admin connection
   (`UPDATE gc_intent SET updated_ms = updated_ms + 1 WHERE op_id = …` — the benign rewrite
   §6.2.1's comment names), then apply the captured candidate. Assert **0 released** and the
   row still present with the bumped stamp: the sweep must not delete a row whose tuple
   moved (a move it cannot tell from a liveness change), and must not report 1. That is the
   drift consequence, and it is a tuple-member test rather than a retry — the distinction
   round 8's record above draws — so the same-millisecond *retry* stays unlisted, argued by
   8(b)'s lock schedule and not by this case.
6. **Crash injection**: with the `internals` seam (or the SQLite failpoint handshake),
   abort (a) before the sweep, (b) inside the sweep, (c) after its commit and before the
   reply; assert the two legal states of §4.2 and that a retried call converges. Precedent
   for the harness style: `backend/sqlite/compact/op.rs:461-490`.
7. **No fast-path regression and no lane on the failure path**:
   `engine/crates/layerfs-store-service/tests/round_trips/fs_calls.rs` W0 bind phase keeps
   its current pins (`store.bind` at `:424-440`; pins checked by
   `tests/support/verify/round_trips.rs:709-731`), but that pin covers only the **admitted**
   bind. Add two measured phases — **measurement-only, not gates**: the probe is `fs_calls`,
   which returns early with a case-less `NOT_RUN` unless `FS818_ARM` names an arm
   (`fs_calls.rs:27-29,96-105,202-205`), and nothing in `.github/workflows/` or
   `tools/ci/test_store_ext4.sh` sets it (only the comment at `tools/ci_tests.py:117`), so
   no lane can record these as PASS; run it by hand with
   `FS818_ARM=sqlite|pg FS818_GROUP=w0 cargo test -p layerfs-store-service --test
   round_trips fs_calls::fs_calls -- --test-threads=1 --nocapture` (one `FS_RT`/`FS_W0`
   sample per case). (a) a **refused admission**, measured on both arms as the probe labels
   `7/refused_bind_sqlite`/`7/refused_bind_pg` — a bind refused by a **live project-scope
   Init**, the reachable refusal (a mount row cannot refuse a bind: the conflict texts
   exclude `mount`, `ops_branch.sql:6`, and two mounts never conflict, §1.3), so (a) is a
   purely-live `Busy` (the sweep is unconditional, §6.2.5, so it pays the extra transaction
   even when it releases nothing); and (b) a refused **`project.hide_path`** over a project
   that holds a same-boot dead mount row and a live foreign-namespace mount row
   (`MountsActive`, one holder), asserting after the refusal that only the live mount row
   remains — measured on both backends as the probe labels
   `7/hide_path_sqlite`/`7/hide_path_pg`. The four labels are not table ids and the verdict
   does not count them; the deletion half of (b) is the counted SQLite unit
   `7/hide_path_delete_sqlite` in `tests/gc/admission.rs` (the SQLite unit mirror drives
   the same fixture; item 1 is the `remove_branch` sibling), which asserts after the
   refusal that only the live mount row remains. Each measured phase must show exactly
   one additional write transaction (the sweep's `BEGIN`/`COMMIT`, one more than the same
   refused call pays today) and its phase's statement texts must contain no `store_lane …
   FOR UPDATE` (`backend/postgresql/session/profile.rs:98`). A settleable dead row cannot be
   parked beside the live Init: the refusing Init's own registration adopts it on the way
   in (a dead *Merge* into another Branch is the one kind that can coexist, through
   `conflicts_for`'s merge pruning, `intents.rs:452-465`), so (a) pins the lane and the
   transaction count, not a delete. The unit case pins the delete as well: `hide_path` is
   the one removal with no own pre-registered intent (`families/project.rs:92-96`), so on
   SQLite it is the only listed case that reaches that wrapper; item 8(b) is the PostgreSQL
   concurrency form of the same call, so a `remove_path` left outside the marker error path
   fails `7/hide_path_delete_sqlite` (no delete) and 8(b) (no sweep, so no deadlock).
   (c) **the post-`admit()` epoch-conflict refusal** (SQLite unit, not a measured phase;
   `tests/gc/admission.rs`):
   delete the stack's `project_epoch` row (the shipped fixture at `:373-380`) and register
   one settleable dead mount row. `gc_remove_path` must return `Conflict("project epoch")`
   *after* `paths::mark` wrote `path_removed` (`removal.rs:218`, then `:229-232`); assert
   after the refusal that no `path_removed` row exists (I2), the deleted `project_epoch`
   row is still absent (I4) and the dead row is gone — `7/path_epoch_conflict`.
   `gc_remove_branch` and `gc_delete_stack` (a fresh dead row each, the same
   deleted-epoch fixture) must return the same `Conflict` from
   `mark_branch_removed`/`mark_stack_deleted` (`history/graph/removal.rs:55-58`,
   `graph/layerstack.rs:154-159`) and settle their dead row too —
   `7/epoch_conflict_removals`; that pins the wrapper around the whole marker transaction,
   which (a) and (b) cannot: (a)'s `Busy` is a registration refusal in `register_in`
   (`intents.rs:539-540`; on SQLite the same call runs through
   `Engine::Sqlite(_) => provider.write(|tx| register_in(tx, intent, false))`, `:956`), and
   (b)'s `MountsActive` is `admit`'s `settle_dead` refusal (`removal.rs:63-65`; on
   PostgreSQL its pre-scan refuses first, `:50-52`) — neither reaches a marker write, so a
   sweep wired only to either function's `Err` passes both.
   `7/path_epoch_conflict` is the only listed removal case that writes a marker and then
   refuses, and the only one where I2 can fail.
   A sweep routed through `provider.write` (`history/statement/transaction.rs:71`,
   `Mode::Write`) takes the lane, so the measured cases (a) and (b) fail if the sweep is
   not `Mode::Admit`; (b) is the keyless call and cannot be inferred from (a). A
   released-count gate would
   make both counts zero and re-hide a sweep that never runs. Record the before/after
   counts in the commit message.
   (d) **the PostgreSQL spec-5 epoch order** (server; `7/path_epoch_order_pg`, NOT_RUN
   without `LAYERFS_TEST_POSTGRES_URL`, the server-absent class of §4.4): `remove_path`
   bumps `project_epoch` (`gc/admission/removal.rs:212`), then reads the frontier (`:217`),
   then writes `paths::mark` (`:218`); SQLite is the opposite order (marker at `:218`,
   bump at `:229`) because its `BEGIN IMMEDIATE` transaction already excludes a writer. No
   listed case pins the PostgreSQL order: the only marker-refusal case,
   `7/path_epoch_conflict`, is SQLite-only, and 8(b) drives `gc_remove_branch`, whose bump
   lives in `mark_branch_removed` — so a patch that "unifies" PostgreSQL with SQLite (bump
   after the frontier read, or after `paths::mark`) passes every listed case,
   `8b/marker_cycle` included. Pin it with transaction-local trigger state on the throwaway
   schema (the `fence.rs:114-131` pattern), as a pair: `AFTER UPDATE ON project_epoch`
   calls `set_config('lfs814.bumped', '1', true)` **and** advances
   `history_meta.next_history_serial` by 1; `BEFORE INSERT OR UPDATE ON path_removed`
   raises unless `current_setting('lfs814.bumped', true) = '1'` **and**
   `NEW.frontier_serial = (SELECT next_history_serial - 1 FROM history_meta WHERE id=1)`
   (the frontier `position::high_water` reads,
   `sql/sqlite/history/position/high_water.sql`). The flag alone caught only the
   after-marker variant: a bump moved between the frontier read and the marker insert has
   already set it, and the marker's `frontier_serial` — the pre-bump
   `next_history_serial - 1` — is then one below the trigger's value, so the frontier check
   is what catches that window; a bump after `paths::mark` leaves the flag unset. A
   successful `gc_remove_path` over **one** dead mount row — the item-7(b) fixture with its
   live foreign-namespace row **omitted** — succeeds only in the shipped order. The foreign
   row cannot stay: `all_project` selects mount rows with no kind filter
   (`sql/sqlite/gc/intent_scope/all_project.sql:5-13`), so `admit`'s PostgreSQL pre-scan
   refuses `MountsActive` (`removal.rs:50-52`) before the bump at `:212`, and a correct
   implementation would fail the case's `Removed` assertion instead. Assert the call
   returned `Removed`, one `path_removed` row exists for the path with that frontier, and
   the dead row is gone.
8. **Concurrency on PostgreSQL — two sweeps, and a sweep against a removal marker** (two
   sessions, the `tests/postgresql_gc/fence.rs:1049-1080` pattern; NOT_RUN without
   `LAYERFS_TEST_POSTGRES_URL` is a gap, as item 3 records):
   (a) **Two refused calls sweeping the same rows.** A conflict scope with ≥2 provably dead
   rows reachable through registrations is only the Merge pair: two dead Merges (the
   `dead_runtime`/`dead_boot` tokens) into different Branches (`:457-462` prunes each from
   the other's registration, so they
   coexist; the precedent is `fence.rs:463-479`), plus one live Merge into a third Branch
   that refuses both calls. Mount rows cannot be the dead pair: every `ops_*` text excludes
   `mount` (`ops_branch.sql:6`), so a dead mount never enters a shared intent's sweep set;
   two non-mount dead rows settle each other at the second registration; and two same-scope
   removals cannot both sweep — the Branch/project key is exclusive (`advisory_keys`,
   `intents.rs:584`; `removal.rs:53`), so the loser waits or dies in `session_lock` before
   any sweep. Sweep once from a refused mount (`ops_branch`) and once from a refused
   `project.init` (`ops_project`). The overlap cannot by itself pin the order: both texts
   are plain scans of the one `gc_intent` heap, so without `ORDER BY` they read the same
   heap order (21, 20 here) and serialise on the same first row; different SQL text is not
   a different row order, and nothing makes their plans differ.
   Pin the statement instead, and pin it by identity: the item-5 `internals` seam must
   return, in `SweepScan`, both the key the sweep chose and the exact `&'static str` it
   hands `tx.query` for its own `_locked` key
   (`gc_intent_ops_branch_locked`/`gc_intent_ops_project_locked`, §6.2 item 1;
   `statements::statement`, `backend/postgresql/history/statements.rs:11`, the
   `include_str!` the engine resolves) — not a `String` copy and not a text the test builds,
   or the assertion proves nothing about the shipped statement. The choice is explicit
   (`_locked` on PostgreSQL, the plain key on SQLite),
   because there is no `_locked`→plain fallback: `statements::statement`'s `other =>` arm
   falls through to SQLite's match, whose miss is `Integrity`
   (`backend/sqlite/history.rs:304`), so a SQLite call that reached a `_locked` key fails
   instead of running a different text. The shared
   `gc_intent_ops_branch`/`gc_intent_ops_project` texts stay plain (no `ORDER BY`, no
   `FOR UPDATE`, §6.2 item 1). Pin **parity** too — as `8a/text_parity`, a unit case that
   needs no server and therefore runs in the `gc` binary on both lanes that run it
   (`store-ext4 --full`, `fast`) — because the `_locked` texts are separate from their
   plain scans (hand copies today; renderings after item 13): each one, with `FOR UPDATE`
   and `ORDER BY op_id` stripped and comments and
   whitespace normalised, must reproduce its plain `sql/sqlite/gc/intent_scope/<key>.sql`
   with `updated_ms` **appended as the sixteenth (last) column of the select list** (the one
   column §6.2 item 1 adds) — and the reverse, so neither file drifts alone. The decode is
   `intent_row` for the first fifteen columns plus raw `evidence` (col 14) and `updated_ms`
   (col 15), not a second decoder. Without that pin a copy that drops a predicate
   (`kind IN (…)`, the `op_id <> $3` exclusion, `all_project`'s branch subquery) still
   passes every listed case: `settle_dead` deletes only rows `place.settleable` judges dead,
   and the fixtures carry two rows, so an extra row a widened copy returns is either dead
   too or absent — the copy loses nothing the fixture can see. On the pinned `_locked`
   text, strip SQL comments and collapse whitespace before requiring `ORDER BY op_id` (a `--`
   comment or a line break must neither satisfy nor break it) and `FOR UPDATE`;
   `EXPLAIN (FORMAT JSON)` of the same text (`PREPARE` + `EXPLAIN EXECUTE` with dummy
   parameters) is the alternative —
   `LockRows` must sit above a node that emits `op_id` order (a `Sort`, or the primary-key
   `Index Scan`), never above a `Seq Scan`. Without `ORDER BY` nothing asks for `op_id`
   order, and this text pin is what keeps it in the shipped statement: 8(a)'s own two
   sweeps cannot fail its absence (unordered, they read the one heap in the same order),
   but the order is **load-bearing in 8(b)** — the sweep must reach the op-20 gate before
   it locks op 21, and an unordered sweep would lock op 21 first, so the marker's `DELETE`
   would block behind it instead of parking. §7.2 keeps the other half: the order cannot
   order the marker's own delete, which is what makes the cycle reachable.

   **Cross-variant — `8a/cross_variant`** (same no-server case set and lanes as
   `8a/text_parity`; item 13 makes the six texts renderings, so the family is pinned as a
   family): the six `_locked` texts must come from the one template, and each rendering must
   be byte-identical to what the resolver returns for its key — reached through `internals`
   (item 5's public mirror gains a rendered-family accessor beside its one-key one; the same
   `#![deny(missing_docs)]` rule applies). A tree scan must find no `_locked` body
   outside the generated output: with committed generation, exactly the six generated
   `sql/postgresql/gc/intent_scope/*_locked.sql` and nothing else; with build-only
   generation, no `_locked` text anywhere under `sql/**`, every `include_str!` for a
   `_locked` key pointing into the generated output; in both shapes, no copy in
   `statements.rs`, in `internals.rs` or in a test. Each rendered text must still strip to
   its own plain text exactly as `8a/text_parity` requires. Rendering pins the variants
   against the template, the scan pins "the generated six are the only copies", and the
   strip pins a rendering built from the wrong plain text; a hand-edited or second-copied
   family cannot pass all three. `8a/text_parity` is not weakened by generation: it is what
   proves each rendered text came from its plain text, not from a near-copy that renders
   too.

   Separately from the concurrency setup below, pin the SQLite `gc_intent_release_tuple`
   text in `8a/text_parity`: it must carry `state <> 'done' AND uncertain = 0`, bind
   exactly four parameters (the tuple without `updated_ms`), and end `RETURNING op_id`,
   because `Transaction::execute` is `query(...).len()`
   (`history/statement/transaction.rs:18-20`) and a `DELETE` without it reports 0 for
   every released row (the shipped counted writes all carry it: `release.sql:3`,
   `insert.sql:24`, `history/paths/advance_epoch.sql:1`). That text is prepared against a
   SQLite connection, so the case still needs no server.
   The PostgreSQL text's prepare/bind/returned-row assertion cannot run there — a
   serverless lane cannot prepare a PostgreSQL statement. It is `8a/release_tuple_pg`
   (`tests/postgresql_gc/fence.rs`), `full-postgresql` only and NOT_RUN without
   `LAYERFS_TEST_POSTGRES_URL`: prepare the PG text the key resolves to, bind the five
   members (including `updated_ms`), and assert exactly one returned row for a matching
   dead row and zero for a stale tuple (e.g. one whose `updated_ms` was rewritten).
   The text is not reachable from that case as the tree stands, so the case names the
   route: `statements::statement` is `pub(crate)`
   (`backend/postgresql/history/statements.rs:11`) in the private `mod backend`
   (`src/lib.rs:6`), while `tests/postgresql_gc/fence.rs` belongs to the separate
   integration crate (`tests/postgresql_gc/main.rs`), which sees only
   `layerfs_persistence`'s public API; `internals.rs` re-exports no statement resolver and
   `Param` is `pub(crate)` (`backend/seam.rs:285`), so the five-member bind (NULL
   `evidence`) cannot ride the engine either. The resolver and the
   `gc_intent_release_tuple` PG text are exposed through the item-5 `internals.rs` seam
   (the same one 8(a) already requires to return the sweep's `_locked` `&'static str`,
   above), and the text is prepared and bound on a `postgres::Client`, with
   `Option<String>` for `evidence` (`None` binds NULL, which is the dead row's value);
   alternatively the one-row half is driven through a real PG sweep and the public catalog
   API (`HistoryCatalog::gc_intents`), but the stale-tuple half cannot ride a sweep — the
   sweep captures and applies its tuple in one transaction — so the prepared text is the
   primary route.
   The two texts are not copies (operator, guard and arity all differ), a PG text with
   `uncertain = 0` is a parse error (`boolean = integer`), and one text cannot bind four
   and five parameters. The concurrency half below is `8a/two_sweeps`.

   Both are shared-key intents, so both reach `register_in`
   alongside the live Merge's session. Insert the dead Merges op 21 before op 20 — the
   insertion order an unordered sweep would read, which is why the case cannot rely on two
   orders differing — start both calls together, and poll the wait side (`pg_locks`: a
   not-granted `transactionid` lock of one sweep on the other's xid; a row-lock holder has
   no `pg_locks` entry, `fence.rs:1018-1043` pattern); a run in which the sweeps never
   overlap is not a pass.
   Both calls must return their original refusal (`BusyOp` on the live Merge), both dead
   rows must be gone, and the live Merge row must still be *present* — "survives" is a
   presence check, not a lock observation: the `pg_locks` poll names no tuple and a
   row-lock holder has no `pg_locks` entry, so the live row's lock is pinned by 8(a)'s
   `SELECT ... FOR UPDATE` text pin (above) on the conflict statement, whose `ops_*` WHERE
   selects every live Merge, not by the poll. A live Merge opened through
   `SharedIntent::begin` draws `op_id()` (`history/gc_admission.rs:325`), so the first
   contended row — and the wait the poll can attribute — may be a dead row either way.
   That is the gate. Record
   `pg_stat_database.deadlocks` before and after as the message, never as the gate: that
   counter is **database-wide** (one database for the whole binary, which runs with
   libtest's default threads, `tools/ci/test_store_ext4.sh:299-303`), so a concurrent
   test's `40P01` — 8(b) forces one — moves it with no bearing on this case
   (`pg_stat_database` counts the database, not the test's schema), and no
   `--test-threads=1` is required. This is the only listed
   case that exercises two sweeps: item 5's `internals` seam is single-threaded over one
   row, and item 7 measures one refused bind and one `hide_path`, never two sweeps.
   (b) **A `project.hide_path` sweep against a concurrent `branch.remove` marker** over two
   dead project-scope Merges. The cycle is not buildable from a `register_in` retry: it
   would need the retry's own live op row I and a dead row R its `settle_dead` deletes in
   one set, and the only route to that set is the Merge pruning, which makes the retry skip
   R (§6.2.1). Build it from the keyless sweep (no own intent,
   `families/project.rs:92-96`) and the marker (lane, `Mode::Write`). Register a live
   `mount` on Branch K with an `op_id` **below 20** (e.g. 19) and mark it `uncertain`
   (`gc_mark_uncertain`), so `hide_path`'s original refusal is `Unresolved` with its
   `op`/`phase` and the ordered scan reaches the mount before the op-20 gate; register two
   dead Merges into different Branches, op 21 before op 20 so the marker's heap-first
   delete is the reverse of the sweep's `op_id` order (load-bearing here: an unordered
   sweep would read the heap 19, 21, 20 and lock op 21 first, so the marker's `DELETE`
   would block on it instead of reaching its `AFTER DELETE` park and the park poll would
   time out); and drive the persistence-level
   `gc_remove_path` and `gc_remove_branch` (marker-only — the store-service wrapper's
   pre-registered intent must not settle the Merges first) for a Branch B ≠ K, so the
   marker's `ALL_BRANCH` does not see the uncertain mount and reaches `settle_dead`. Hold
   the op-20 row `FOR UPDATE` from the test's admin connection (`schema.admin`,
   `tests/support/pg/connection.rs:66-72`) and take a session-level advisory gate
   (`pg_advisory_lock`, which outlives the admin's `COMMIT`). Start `hide_path` first, and
   poll the wait side for the sweep's session (`application_name`,
   `conninfo::with_option`): a `pg_locks` row with `NOT granted` and
   `locktype='transactionid'` is the sweep waiting on the admin transaction's xid
   (`txid_current`); a row-lock holder has no `pg_locks` entry, so the "holds the uncertain
   row" half is read from the order (op 19 is locked before the scan reaches 20), not from a
   held lock. Then start `branch.remove`. Its conflict scan reads the heap, op 21 before
   op 20 (`all_branch.sql`, no `ORDER BY`), and `settle_dead` deletes row by row (`release_in`,
   one `DELETE ... WHERE op_id = $1` per row, `gc/admission/intents.rs:403-412`), so an
   `AFTER DELETE` trigger on that one row (the test-installed trigger pattern of
   `fence.rs:114-125`, checking `current_setting('application_name') = '814-marker'` so
   only the marker parks — the sweep carries `814-sweep`, below) stops the marker *after*
   op 21 is deleted and before it asks for op 20: the marker
   holds op 21's deleted tuple and is in no wait queue for op 20. Poll `pg_locks` for the
   marker's not-granted `advisory` wait to know it is parked, then release the admin's
   `FOR UPDATE` (not its session gate): the sweep is the only waiter for op 20, so it takes
   it and queues on op 21 — confirm that with `pg_blocking_pids(<sweep pid>)` naming the
   marker, not the admin. Then release the gate: the marker reaches op 20 and queues on the
   sweep, which is the cycle, complete with nothing having raced for op 20. (A `BEFORE
   DELETE` trigger would not do: it fires before the delete, so op 21 is not yet deleted
   when the marker parks and the sweep would take that row too; and a trigger on the op-20
   row fires only after the marker has already queued on op 20's holder. Without the park
   the marker can only be queued on the admin's xid before the release, and
   `XactLockTableWait`'s `ShareLock` on that xid is granted to every waiter at once — the
   sweep and the marker then race for op 20, and a marker win leaves no cycle.)
   Pin the shared text too: this case requires the shared `gc_intent_all_branch` and
   `gc_intent_all_project` texts (`all_branch.sql`, `all_project.sql`) to contain neither
   `ORDER BY` nor `FOR UPDATE`; the sweep's order and lock live on its own
   `gc_intent_all_project_locked` (§6.2 item 1). Were the order on `gc_intent_all_branch`,
   this marker's `settle_dead` would read op 20 before op 21, never reach the `AFTER DELETE`
   park, and the poll would time out.
   Pin the victim by arming margin, not by a tiny timeout. Each new lock wait arms one
   `DEADLOCK_TIMEOUT` check (PostgreSQL 17, the version the suite runs —
   `docs/architecture/engine/store/testing.md:143`; `store-ext4.yml:144` — and the
   lock-manager path is unchanged from 15: `CheckDeadLock` aborts the process that detects
   the cycle), and the sweep's check is armed when it starts waiting on op 21 (`T0'`),
   while the cycle only exists at `T1 = T0' + G`: G is the test's `pg_blocking_pids`
   confirmation plus the gate release, two round trips and a ≥10 ms `pg_locks` poll loop,
   tens of milliseconds unloaded and unbounded on a loaded CI. The binding gap is `G`
   against the sweep's derived timeout: because the timeout is `default - 100 ms`, a
   larger measured default widens the only binding margin (`G < default - 100 ms`), while
   the marker's check at `T1 + default` is later by `G + 100 ms` and never binds. Give
   **only** the sweep's session the derived timeout, measured from the server first: 900
   ms at a 1 s default, 1.9 s at 2 s. The 100 ms is the floor for a loaded runner, not a
   formula. Record the observed victim (which backend gets the `40P01`, from the
   marker/sweep tags) in the message, because the database-wide counter only says a
   deadlock happened. This case runs only in the scheduled/manual
   `full-postgresql` lane — `LAYERFS_TEST_POSTGRES_URL` exists only there
   (`store-ext4.yml:119-144`) — so a margin miss is a nightly flake, not a PR blocker.
   Measure the server default before building either handle: open a plain `admin()`, run
   `SHOW deadlock_timeout`, and derive the sweep's timeout through one pure helper,
   `sweep_timeout(default)`, not inline arithmetic: `None` when
   `default.saturating_sub(100 ms) < 900 ms` (`default < 1000 ms`), else
   `Some(default.saturating_sub(100 ms))`. The subtraction must saturate — or be a
   `checked_sub` whose `None` is the helper's `None` — because `Duration - Duration` (and
   an unsigned millisecond subtraction) panics below 100 ms, so a plain subtraction turns
   the ≤100 ms case into a panic instead of `None`. Unit-test the helper on 1 s → 900 ms,
   2 s → 1900 ms, 999 ms → 899 ms → `None`, 100 ms → 0 → `None` and 1 ms → 0 → `None`
   (the saturation; `deadlock_timeout`'s server minimum is 1 ms); that is what makes the
   derivation falsifiable, because item 8(b)'s `SHOW == timeout` assertion cannot catch a
   wrong formula (both sides always agree). The strict `<` stays: 1 s must give exactly
   900 ms (a `<=` would make CI's 1 s default NOT_RUN), and 999 ms must give `None`.
   The floor is a margin policy, not an impossibility: 500 ms would leave a 400 ms sweep
   timeout, still far above `G` unloaded, but this lane arms 900 ms and declines to run
   below it; only `default <= 100 ms` (whose saturated `default - 100` is 0) is
   unreachable in practice, and the floor already excludes it. On `None`, print the
   measured default and return NOT_RUN (the guard class of §4.4) before building either
   handle. The order is required: the sweep's
   conninfo carries `options="-c deadlock_timeout={timeout}"` and `open_writable`
   connects eagerly (`config/postgresql.rs:182`, from `open_writable` at `:73`), so the
   case must take the helper's `None` branch and return before it builds either handle.
   Build the two handles from separate conninfo strings, because `Schema` has one `url`
   that `selection()`/`create`/`open`/`admin` all read
   (`tests/support/pg/connection.rs:33-73`) and the precedent opens both call sessions
   from it (`fence.rs:1054-1080`): `create` on the unmodified `schema.url`, the marker's
   `PostgresHandles::open_writable` on `PostgresSelection::new(&marker_url, &schema.name)`
   with `marker_url = conninfo::with_option(&schema.url, "application_name", "814-marker")`
   (the native keyword, not `options`, so the marker keeps the server default), and the
   sweep's `open_writable` on the same schema name from a second conninfo that adds
   `application_name="814-sweep"` the same way and
   `options="-c deadlock_timeout={timeout}"` (`tests/support/pg/conninfo.rs:9`; a
   superuser setting, `user=postgres` in CI). Do not mutate the `pub` `Schema.url`:
   `admin()` builds every client from it (`tests/support/pg/connection.rs:67-72`), so a
   mutation would make `admin()` read the sweep's value, run the admin gate and poll
   clients at it, and fail its own "above the sweep" assertion. The trigger's `current_setting('application_name')` check then sees
   `814-marker` on the marker's backends and not on the sweep's, so only the marker parks.
   Assert the settings per session before starting: `SHOW deadlock_timeout` on a client
   opened from each conninfo — the helper's value for the sweep's, and for the marker's the
   server's own default measured above, required to be above the sweep's timeout rather
   than hard-coded `1 s`. That read is faithful because nothing
   in the tree sets `deadlock_timeout` (only the
   `backend/postgresql/acquisition/cleanup.rs:38` comment), CI's keyword string has no
   `options` (`store-ext4.yml:132`), and the marker's backend uses the same url/role/db as
   `admin()`. That is only sound for one directly reached server, so detect the two other
   shapes before measuring. A multi-host or service-indirected conninfo is refused
   statically: `host=`/`hostaddr=` with a comma, a URL authority with a comma, or a
   `service=`/`target_session_attrs=` keyword — the same two conninfo forms
   `tests/support/pg/conninfo.rs:9,24` already rewrites (`with_option`,
   `with_failing_first_host`). A front-end pooler is detected on
   the sweep's own session, where the derived setting has to have reached the server: libpq
   applies `options` on the client connection, so a pooler that does not carry it to the
   server answers with the server's default instead of the helper's value, and that `SHOW`
   mismatch is this guard class, not a code failure. Skip (NOT_RUN) the case for either
   shape, printing `NOT_RUN[<case>]: <reason>` through the §4.4 sink (an unmet acceptance
   case, never a pass).
   After the cycle completes the forced `40P01` is the sweep's own, so the database-wide
   counter moves (`pg_stat_database.deadlocks`; record it as the message, not the gate —
   it counts the database, not this schema). Assert: `branch.remove` returns `Ok` — the
   marker is not the victim, so the `40P01` was the sweep's and its deferral ran;
   `hide_path` still returns the original `Unresolved` carrying `op`/`phase` (the SDK
   detail, `lookup.rs:53,71`), never a sweep-leaked `Busy` (empty detail); neither panics
   nor returns `Unknown`; and the uncertain mount row survives.
   A store-scope compaction row cannot serve as either fixture: a provable one is settled
   by the next registration's tx1, and that clear lands only if the registration commits
   (§3.3) — a lone residue is the Store's only row, so it is not a two-row fixture.
9. **Chaos (when the harness exists)**: ≥2 hosts on one PostgreSQL Store; per seed assert
   (i) each host's own kill-residue is gone after its next call — a refused call's sweep for
   a mount/init/merge/removal row, and a lone compaction residue in the next registration's
   own tx1, which normally commits; a rolled-back tx1 leaves it to that call's sweep — (ii)
   the set contains only rows that no live host can prove dead, (iii) no row whose owner was
   live at settle time is ever deleted (a watcher process asserts this). The run must print the
   kill granularity (process vs container, §8.1) and the leftover rows per seed, so the
   "19/20" becomes a diagnosis rather than a score.
10. **Doc**: update `gc-runbook.md` §2/§5 with "a refused GC call still settles the dead rows
   it can prove dead" and with the operator's remaining duty (rows from machines that will
   never return, cleared with `store.repair_mount_holders` — already named at `:156`). This
   is the same-commit architecture-doc rule.
11. **The `project.delete` wrapper — `gc_delete_stack`.** Items 1, 7(b) and 8(b) drive
   `gc_remove_branch` and/or `gc_remove_path`, but no item drove `gc_delete_stack`
   (`gc/admission/removal.rs:103-145`; marker `:142`), the one wrapper whose admission is
   `hold_project=false` over an `ALL_PROJECT` scan (`:131-140`), so a `delete_stack` left
   outside the failure-path sweep — or one admitting with a `hold_project=true` value, or
   over a scan that is not the admission's — passed every listed case. Add the sibling of
   item 1 (SQLite `11/delete_stack_refused_sqlite`; the PostgreSQL variant is
   `11/delete_stack_refused_pg` and runs only in `full-postgresql`, NOT_RUN otherwise): a
   dead same-boot mount row (`dead_mount`, `tests/gc/admission.rs:453`) and a live
   foreign-namespace mount row (`placed_mount`, `:552`) on one project, then
   `gc_delete_stack(project, 1_000, &removal(project, <fresh op>))`; assert `MountsActive`
   with exactly one holder (the foreign mount's `op`, `sandbox` and `machine` preserved),
   and after the refusal assert `gc_intents(Branch)` holds only the foreign row — the dead
   row must be gone. Before the fix SQLite's marker `admit()` settles the dead row inside
   the transaction the refusal rolls back (§6.2 item 2); after it, the failure-path sweep
   persists the adoption. The unnamed-project half below is
   `11/delete_stack_unnamed_sqlite`, and the `hold_project` pin is
   `11/delete_stack_hold_project_pg` (only `full-postgresql`).
   **Second half — the unnamed intent the store-service helper builds.** `removal()` names
   the project (`tests/gc/admission.rs:116-124`), and that name is the `$2` both
   `delete_stack`'s admission (`:135-139`) and a re-derived `conflicts_for` scan
   (`intents.rs:475-483`) bind — so the first half covers only the named shape. The
   store-service helper builds the other one: `delete_stack`
   (`layerfs-store-service/src/history/project_delete.rs:49-55`) takes
   `project_removal_from_id` (`history/gc_admission.rs:148-150`) →
   `project_removal_at(…, None)` (`:162-173`), so its intent carries no project name while
   the admission still binds `record.name`. Both shapes reach this boundary: the control
   layer registers a named intent
   (`control/crates/layerfs-store/src/data/project/delete/run.rs:597`, `Some(project)`) and
   its worker fills the name from the Stack record when the frame has none
   (`data/project/delete/worker.rs:68-90`); `project_removal_from_id` is what the
   store-service helper and its callers (`tests/removal/admission.rs:252`) use. The second
   case stays in `tests/gc/admission.rs` and builds that shape inline rather than calling the
   helper: the function is a `layerfs-store-service` item (`history/gc_admission.rs:148-150`),
   and `layerfs-persistence` has no store-service dev-dependency
   (`Cargo.toml:28-29,34-35`), so it builds
   `GcIntent::operation(op, GcIntentKind::Removal, GcScopeKind::Project, project.as_slice())
   .owned(Some(<live runtime>), Some(<this boot>))` with **no** `.named`: `project` stays
   NULL — the field this half drives — mirroring `project_removal_at(…, None)`, whose owner
   tokens the fixture stands in for. It asserts the same two things.
   (The helper's *refusal* is driven by only one test, and that test has no
   `dead_runtime`/`placed_mount`/`this_boot` fixture:
   `layerfs-store-service/tests/removal/admission.rs:252` drives
   `project_delete::delete_stack` and builds its intents through the service. The helper is
   not reachable only from there: `delete_stack` is also called at
   `api/crates/layerfs-api/tests/project/list_intersection.rs:62` and `list_worker.rs:95`,
   and `project_removal_at` by control production
   (`control/crates/layerfs-store/src/data/project/delete/run.rs:597,645`,
   `worker.rs:77,135`). The inline-builder placement holds because no crate that reaches the
   helper has the fixtures, not because nothing else calls it.)
   On this fixture both scans reach the two rows — they are Branch rows of the
   project's own Branch, so `ALL_PROJECT`'s branch subquery
   (`all_project.sql:6-13`) finds them with or without `$2`. The pair's `$2` is
   load-bearing only for a Branch-scope intent whose `branch` row is gone; §6.2.6
   states the lemma that no shipped Branch-delete path produces one. The shipped
   stack-wide row delete is compaction — `delete_stack_batch`
   (`backend/postgresql/compact/cleanup.rs:445`, branch `DELETE` `:511-512`,
   run at `:729-731`), and the SQLite rebuild
   (`backend/sqlite/compact/build.rs:218-219` copies only `kept_node` Branches)
   — not `remove_layerstack`: its trait default is `Unsupported`
   (`core/crates/layerfs-history/src/catalog/contract.rs:545`), its persistence
   override (`history/catalog.rs:268`) has no production caller (only tests,
   e.g. `tests/history/layerstack_removal.rs:111,119`), and `project.delete`
   only writes the marker (`store-service/src/history/project_delete.rs:49-55`).
   Compaction's `kept_node` closure retains a Branch named by a live intent
   only while its stack is live (it has no own or stack marker,
   `kept_node_mark.sql:9-11`); a Branch in a stack carrying
   `layer_stack_retired` is not a root there, and compaction's Store-exclusive
   key, not `kept_node`, excludes it; `delete_stack`'s
   project-exclusive key (`removal.rs::admit`) is transaction-scoped and protects
   the marker only, released on its rollback before the failure-path sweep
   (§6.2 item 2).  The v4 premise that this made the detached row unreachable is
   **false**: the `branch.remove` read → register race in §6.2.6 registers the
   intent before the retirement, and compaction then deletes the Branch row
   while cleaning only compaction-kind intents.  Fix A closes it in
   `register_in` (`validate_scope` before `settle_dead`); the sweep's own gate is
   `admit_ran` (I5), and I9 is the pair rule (the scan is the admission's pair,
   not the slot's `None`/`Some`).  `name_taken`
   (`history/graph/layerstack.rs:69-71`) covers only cross-stack LayerStack-name
   collisions and is not the argument for this premise. The two scans agree on
   every writer-reachable Store under fix A; the model's detached row is
   writer-unreachable (59) and reachable only in the validation mutant (60).
   The half therefore drives the NULL-`project` shape (the one this helper builds) rather
   than distinguishing the scans; a sweep that narrowed the scan (dropped the branch
   subquery, filtered by `project`, or switched `ALL_PROJECT` for a kind-filtered text)
   fails it, and the pair itself is the §6.2 rule above.
   **`hold_project` is not observable from one session.** The flag is read only at
   `removal.rs:26,36-38`, inside `if postgres`, and takes the project key *shared*
   (`lock_scope(…, 2, stack, true)`) before the pre-scan; a refused call returns at `:51`
   and never reaches the exclusive take (`:53`), and on SQLite the whole block is skipped,
   so a one-session refusal is identical with either value — this item does not claim
   otherwise. Pin it on PostgreSQL (server present; NOT_RUN otherwise) with a second
   session holding the project key: `pg_advisory_lock(advisory_key(catalog, 2, stack))`
   (`intents.rs:733-745`, key shape `:608-618`; the derivation a test replicates for the
   Store key at `tests/postgresql_gc/compact.rs:1013-1028`), with the live foreign mount row
   present, and poll `pg_locks` for a not-granted advisory request (the `8(b)` pattern):
   with `hold_project=false` the keyless pre-scan (`:39-52`) refuses `MountsActive` before
   `:53` and no wait appears, while `hold_project=true` queues at `:36-38` — the wait, not
   a timing margin, is the failure. Release the key after the poll so a wrong
   implementation's call can finish and report instead of hanging the lane.
   The shipped `project.delete` path is the same call under a pre-registered own intent
   (`layerfs-store-service/src/history/project_delete.rs:83`), so this case plus item 3's
   pre-registration covers the wrapper. It is listed after item 10 only to preserve the
   existing item numbers; it ranks with items 1 and 3.
   **Third half — fix A's writer-reachable detached row.** The race above is the
   fixture's core: create project P and Branch B; register a Branch-scope Removal
   intent through `gc_register(&branch_removal_intent)`; commit
   `layer_stack_retired` for P's stack through a concurrent `project.delete` (or
   drive the same-home retry), and let `gc_remove_branch(B)` return
   `Missing(Branch)` before the caller's release (a crash/abandoned release, or the
   direct `gc_register` shape of §6.3 item 3). Then compact (PostgreSQL
   `delete_stack_batch`), reuse P's LayerStack name for a new project, and drive
   the new project's **refused** `delete_stack` through the unnamed
   `project_removal_from_id` intent (`$2` NULL). Assert the old Branch-scope intent
   is absent from every `all_project` scan: with fix A the registration never
   happened (the stack was already retired), so `gc_intents(Branch)` is empty, no
   row is reachable by `project = $2`, and the new project's refusal reports only
   its own rows. The same test with a live registration and a crash before release
   must show `project.delete`'s own registration settling the Branch-scope intent
   *before* the marker (a live owner refuses `Busy`, an uncertain one
   `Unresolved`), so compaction never sees a live intent for the stack. On SQLite
   the registration half is `11/branch_register_refused_sqlite`; the PostgreSQL
   half is `11/branch_register_refused_pg` and the full compaction/name-reuse
   fixture is `11/name_reuse_detached_pg` (both `full-postgresql`, NOT_RUN
   otherwise). A mutant without the `register_in` validation registers the
   detached row (the §6.2.6 race) and fails the SQLite half; the PG half is the
   backend where compaction makes it permanent.
   **Fourth half — the `admit_ran` gate.** Two SQLite units, mirrored on
   PostgreSQL (`full-postgresql`, NOT_RUN otherwise):
   `11/admit_ran_branch_sqlite`/`11/admit_ran_branch_pg` drive `gc_remove_branch`
   when `branch::branch` returns `Missing(Branch)` (the Branch was retired between
   the caller's name read and the marker), and
   `11/admit_ran_path_sqlite`/`11/admit_ran_path_pg` drive `gc_remove_path` when
   `layer_stack` returns `Missing(LayerStack)`; each fixture also places a dead
   same-boot project-scope row that the failed call's `admit` would have scanned.
   The assertion is that the refusal leaves that row unchanged and writes no new
   `gc_intent` row: `admit_ran` is false, so there is no admission pair and no
   sweep. A mutant that sweeps on any `Err` deletes the row (or opens the extra
   write transaction), and a mutant that treats the slot/`None` as the only gate
   cannot express the `remove_branch` Branch read at all. Both wrappers must be
   asserted, because `remove_path`'s pre-admit `Missing` has no slot and
   `remove_branch`'s has no slot and a different pair. The retry half is the
   model's 65–67, not a separate store test: the existing retry units cover the
   tuple; a store-level reappearance between the sweep's scan and delete is a
   PostgreSQL row-lock schedule, so it is pinned by the model and the §6.3 8(a)
   text, not by a deterministic single-process test.

12. **Store scope — the `store.compact` registration.** No listed case registered a
    Store-scope intent, yet the sweep's `GcScopeKind::Store` arm
    (`gc/admission/intents.rs:470-474`) is the one the reported symptom's `store.compact`
    path takes (`backend/postgresql/compact/run.rs:314` → `register_separately`,
    `intents.rs:951-997`). SQLite unit: register a Store-scope `Compaction` intent with a
    fresh live op (`GcIntent::operation(op, Compaction, Store, catalog)` `.owned(…)`,
    precedent `tests/gc/admission.rs:279-287`) over a dead same-boot mount row
    (`dead_mount`, `:453`) and a live foreign-namespace mount row (`placed_mount`, `:552`);
    `gc_register` must refuse `MountsActive` with exactly one holder (the foreign mount's
    `op`, `sandbox` and `machine` preserved) and leave no row for the compaction's own
    `op_id` (I1); after the refusal `gc_intents(Branch)` must be `[the foreign row]` — the
    dead row gone. This fails an implementation whose Store-scope `scope_conflicts` arm is
    missing (no refusal at all: the compaction registers over the dead mount), and one whose
    arm ran the wrong text (with
    `OPS_STORE` the kind filter drops both mount rows, `ops_store.sql:6`; `ALL_STORE`
    includes them, `all_store.sql:5-6`), and one whose failure-path sweep skips Store scope
    (the refusal is right, the dead row survives). It drives a Store-scope *intent* over two
    Branch-scope mount rows: it does not revive a store-scope *row* as a sweep fixture,
    which item 8's last paragraph still rules out. PostgreSQL sibling (server present;
    NOT_RUN otherwise, server-absent class): the item-3 shape on
    `tests/postgresql_gc/fence.rs` — the same two mount rows on throwaway sessions, closed,
    then the same compaction registration on a fresh session; the compaction takes the
    Store key exclusive (`advisory_keys`, `:584-599`), so with the owners' keys released
    the refusal must come from `register_in` with the foreign row the only holder, and the
    dead row gone after it.

13. **The six `_locked` texts are generated (implementation check).** They are six
    hand-written near-duplicates today (`gc_intent_{ops,all}_{branch,project,store}_locked`,
    §6.2 item 1), and 8(a)'s `text_parity` pins each one only against **its own** plain
    text: a family that stays pairwise consistent while drifting as a family — a predicate
    dropped in one `all_*` variant only, `updated_ms` placed before the fifteenth column in
    one variant and after it in another, a comment naming the wrong scope — passes every
    listed case. Require one template whose scope (ops/all × branch/project/store) is a
    generator parameter and build-time generation of the six texts, so the family cannot be
    edited copy by copy; a single parameterised scope text is acceptable only if it keeps
    the six statement keys, each variant's WHERE and 8(a)'s strip-to-plain parity.
    Nothing in the design changes: the predicates, the fifteen-plus-`updated_ms` column
    order, `FOR UPDATE` and `ORDER BY op_id` are the same bytes, generated instead of
    hand-written.
    Acceptance is 8(a)'s cross-variant case `8a/cross_variant`, and the item adds no id of
    its own: it renders the six from the template, requires each rendering to be
    byte-identical to what the resolver returns for that key (through the item-5 seam),
    requires a tree scan to find no `_locked` body outside the generated output — a second
    copy in `sql/**`, in `statements.rs` or in a test fails it — and re-runs
    `8a/text_parity`'s strip on the rendered texts. §8 item 11 fixes where the generation
    runs.

14. **Bound the locked scan (implementation check).** On PostgreSQL the sweep's
    `SELECT … FOR UPDATE` runs over the whole candidate set before it judges, so every
    candidate row is held from the scan until the sweep's `COMMIT`: a conflict set larger
    than the fixtures — many dead Merges, a long-abandoned Store, a slow caller between the
    lock and the commit — blocks every concurrent registration that conflicts with any of
    those rows for an unbounded time, and each delete round trip extends the hold. Require
    a `LIMIT` on the locking scan and a batch loop, one transaction per batch (scan, lock,
    judge, delete, commit, then the next batch), plus a max-candidate cap on the loop: past
    the cap the remaining rows are left and reported `left(too-many)` (§6.3 item 15)
    instead of scanned, so a pathological set cannot pin the failure path open forever. The
    caller's refusal does not change (§6.2 item 2); only the number of short transactions
    does. §6.2 item 5's "one short `BEGIN`/`COMMIT`" is the one-batch case, which is exactly
    what item 7's fixtures fit; a set of N candidates with batch size B pays ⌈N/B⌉.
    The loop must make progress when a batch releases nothing: a row whose tuple no longer
    matches (the drift of §6.2.1) or an `uncertain` row stays in the scan, so a naive "scan
    from the top, delete, repeat" re-selects it forever. Either keyset the scan by `op_id`
    (which is already its order) or skip judged candidates in memory; the choice is pinned
    by the test, because a 0-released batch that is re-scanned is a livelock, not a
    deferral.
    Acceptance: `14/bounded_scan_sqlite` — a candidate set N = 3×B beside the live foreign
    row that forces the refusal; after the refusal no dead row remains (complete cleanup)
    and the seam records ⌈N/B⌉ batch applies, each binding at most B candidates — and
    `14/bounded_scan_pg` (NOT_RUN without `LAYERFS_TEST_POSTGRES_URL`, the §4.4 class) — the
    item-5 seam pauses the sweep at a batch boundary while its session
    (`application_name=814-sweep`, the 8(b) conninfo pattern) holds that batch; a second
    session's `register_in` of a dead row in a later batch completes with no `pg_locks`
    not-granted wait on the sweep's xid (bounded locks), and after the resume all N dead
    rows are gone (complete cleanup). A whole-set `FOR UPDATE` fails the PG half at the
    no-wait assertion; the cap's absence fails `15/debt_metric_sqlite`'s `too-many` half; a
    loop that re-scans a 0-released row fails the SQLite half's batch count.

15. **Observability for the deferred debt (implementation check).** When the sweep itself
    is deferred, the dead rows stay for the next refused call: `Busy` (a row-lock
    `lock_timeout` or a `40P01`, §6.2.1), `Unknown` (a lost reply, §8 item 3), or the
    `too-many` cap of item 14. With no later refusal they stay forever, and today nothing
    records that they were left — the same silence §8 item 5 describes for the
    foreign/uncertain residue. Require a structured record on the leave path: a
    `gc_debt_rows` counter whose value is the number of rows left and whose `reason` is a
    closed label (`busy`, `unknown`, `too-many`, `row-changed`), and, where the crate's
    diagnostics are used, the same fields (`event`, `reason`, `rows`, `scope`, `op`) in the
    structured line. Record only when rows are left — a sweep that released everything
    records nothing — and never let the record change the call's result (the rule
    `gc/metrics.rs` already states for `record_run`). Route it through that module's
    process registry plus thread capture (the `CompactMetricsCapture` pattern), so a
    process total exists for `store.status` and a test can observe only its own thread; the
    label set is a closed enum, so no Store name, pid or op id becomes a label.
    Acceptance: `15/debt_metric_sqlite` — (i) a refusal whose sweep releases every candidate
    records **no** `gc_debt_rows` sample; (ii) a candidate set above the max cap stops at the
    cap, leaves the rows past it and records exactly their number with `reason="too-many"`,
    and the refusal is the same one the released-all call returned; (iii) a unit on the
    recording helper pins the closed reason set, so a fourth reason cannot appear without a
    recorded label — and
    `15/debt_metric_pg`, asserted inside `5/sweep_drift_pg` (the precedent is
    `4/invariants_pg` inside `3/pg_permanent`): the drift half's 0-released sweep records
    exactly the rows it left with `reason="row-changed"`. The `busy`/`unknown` reasons sit
    on the same emission site; `busy` is reachable only as 8(b)'s forced `40P01` (whose
    assertion is the refusal, not the count) and `unknown` needs a lost reply, so neither
    is a deterministic case — (iii) pins their labels and the site is one function.
    A periodic reclaim — a background sweep, or a `store.status` read that lists the debt
    (§8 item 5's "report the residue") — is a possible follow-up, not part of Option A:
    the counter is what lets that decision be made without waiting for a refusal.

**Case table (the ids the §4.4 sink records; the parser requires one PASS record per
row).** An item is unmet when any of its cases is not PASS (a *N*, or an id with no
record); an item whose cases are all in *N* is the degenerate case. Item 10 has no case (a
doc edit) and is not counted; item 13 is counted through 8a's `8a/cross_variant` and adds
no id of its own; item 9 has no runnable case — the chaos harness does not
exist in this tree (§1.2, §7.3) — so it emits no id and is excluded from the table, and its
acceptance stays unmet until the harness lands. Cases 4, 5, 6, 11, 12 and 14 exist on both
backends, so each half carries a `_sqlite`/`_pg` suffix; case 7's (a)/(b) phases are probe
measurements only and carry no table id, while `7/hide_path_delete_sqlite` is the SQLite
unit that gates the deletion half, and `7/path_epoch_conflict`/`7/epoch_conflict_removals`
are SQLite-only and `7/path_epoch_order_pg` is `full-postgresql` only. Every sqlite id runs
in the `gc` binary (`layerfs-persistence`), which `store-ext4 --full` and `fast` run — not
`store-ext4 --quick` (its module subset, `test_store_ext4.sh:396-408`) or `nightly`
(slow/heavy targets only).

| Item | Case ids (`PASS[<case>]` / `NOT_RUN[<case>]`) | Lane that owns it |
| --- | --- | --- |
| 1 | `1/retained_adoption` | sqlite: `store-ext4 --full`, `fast` |
| 2 | `2/place_view` | sqlite: same two lanes |
| 3 | `3/pg_permanent` | `full-postgresql` only (`store-ext4 --full`, schedule/manual) |
| 4 | `4/invariants_sqlite` (I1/I2/I4), `4/invariants_pg` (I1) | sqlite: `store-ext4 --full`, `fast` / `full-postgresql` |
| 5 | `5/sweep_retry_sqlite`, `5/sweep_uncertain_sqlite`, `5/sweep_drift_pg`, `5/sweep_retry_pg`, `5/sweep_uncertain_pg` | sqlite: `store-ext4 --full`, `fast` / `full-postgresql` |
| 6 | `6/crash_before_sqlite`, `6/crash_inside_sqlite`, `6/crash_after_sqlite`, `6/crash_before_pg`, `6/crash_inside_pg`, `6/crash_after_pg` | sqlite: `store-ext4 --full`, `fast` / `full-postgresql` |
| 7 | `7/hide_path_delete_sqlite`, `7/path_epoch_conflict`, `7/epoch_conflict_removals`, `7/path_epoch_order_pg` | `7/hide_path_delete_sqlite`, `7/path_epoch_conflict`, `7/epoch_conflict_removals`: sqlite: `store-ext4 --full`, `fast`; `7/path_epoch_order_pg`: `full-postgresql` only |
| 8a | `8a/text_parity`, `8a/cross_variant`, `8a/release_tuple_pg`, `8a/two_sweeps` | `8a/text_parity`, `8a/cross_variant`: sqlite: `store-ext4 --full`, `fast` (no server); `8a/release_tuple_pg`, `8a/two_sweeps`: `full-postgresql` |
| 8b | `8b/marker_cycle` | `full-postgresql` only |
| 11 | `11/delete_stack_refused_sqlite`, `11/delete_stack_unnamed_sqlite`, `11/branch_register_refused_sqlite`, `11/admit_ran_branch_sqlite`, `11/admit_ran_path_sqlite`, `11/delete_stack_refused_pg`, `11/delete_stack_hold_project_pg`, `11/branch_register_refused_pg`, `11/name_reuse_detached_pg`, `11/admit_ran_branch_pg`, `11/admit_ran_path_pg` | sqlite: `store-ext4 --full`, `fast` / `full-postgresql` |
| 12 | `12/store_scope_sqlite`, `12/store_scope_pg` | sqlite: `store-ext4 --full`, `fast` / `full-postgresql` |
| 14 | `14/bounded_scan_sqlite`, `14/bounded_scan_pg` | sqlite: `store-ext4 --full`, `fast` / `full-postgresql` |
| 15 | `15/debt_metric_sqlite`, `15/debt_metric_pg` (asserted inside `5/sweep_drift_pg`) | sqlite: `store-ext4 --full`, `fast` / `full-postgresql` |

**Verdict.** The acceptance is the case set above: **cases *S* PASS, *N*
NOT_RUN/unmet; an item is unmet when any of its cases is one of the *N*, and an unmet item
means NOT_COMPLETE, never PASS.** *S* counts the table ids with a PASS record on the lane
that owns them: `PASS[<case>]` from the §4.4 sink, or the runner's id-named status line
where test output is not forwarded (libtest's `test <module>::<case> ... ok` in the
harness, nextest's `PASS [...]` line on `fast`). Each
`NOT_RUN[<case>]: <reason>` line is one of the *N*; an id with neither a PASS nor a NOT_RUN
record — a filtered-out test, a case-less early return, a test the lane never invokes — is
unmet, never counted as *S*. The ids are exactly the table's, so a silent non-run cannot be
counted. A half-run item — item 11's `_sqlite` cases run on every lane that runs the `gc`
binary while its `_pg` siblings skip, and items 4, 12 and 14 have the same split — is therefore
unmet, not half-passed: the per-case split is what makes it countable, and a `_pg` NOT_RUN
counts the PG half even when its `_sqlite` sibling passed. The sqlite ids must pass on at
least one of the two lanes that run the `gc` binary (`store-ext4 --full`, `fast`);
`store-ext4 --quick`'s module subset and `nightly`'s slow/heavy targets do not invoke it,
so they cannot record an id. The `_pg` ids can pass only in `full-postgresql`, the one lane
with `LAYERFS_TEST_POSTGRES_URL` (`store-ext4.yml:119-144`). The list is not reported as
satisfied until *N* is empty over both groups.

### 6.4 Explicit non-goals


* No change to `owner_dead`/`settleable`; no adoption of another boot, another namespace, or
  an uncertain row.
* No new public GC verb: `store.repair_mount_holders` is already the shipped operator
  surface (§3.3), and the fix does not depend on it.
* No lease/heartbeat.
* No reordering that puts the sweep on the admitted path (that is A1, and it is only
  justified if measurement asks for it).
* No change to the admitted path's `settle_dead` (`intents.rs:395-412`, called from
  `register_in` `:532` and `removal::admit` `:56`) or its `release_in` applier (`:773-776`): its
  `op_id`-only delete keeps the tx1 window open. That race is pre-existing, PostgreSQL-only
  (SQLite's single writer closes it), and tracked as its own issue (§8 item 10); this option
  neither fixes nor widens it.

---

## 7. 依赖

### 7.1 `#776` lost-`COMMIT`

The existing guard is the closest thing to a cross-host liveness proof and the natural base
for Option C:

* `gc_op` records `pid`, `backend_start`, `usename` and the incarnation
  (`gc-runbook.md` §1/§2).
* `HistoryProvider::store_key_held_by` (`gc/admission/intents.rs:840-864`) answers "does this
  backend hold the Store's exclusive advisory key?" from `pg_locks`.
* `resolve_lost_commit` (`backend/postgresql/compact/cleanup.rs:118-151`) runs **before** the
  exclusive key is claimed (`backend/postgresql/compact/run.rs:285`, claim at `:289`): a
  recorded owner that
  still holds the key is live (`Busy`, never terminated); one that does not is a lost reply,
  and exactly that `(pid, backend_start, usename, datname)` backend is terminated and polled
  away (`terminate_recorded_owner`, `cleanup.rs:153`). `settle_leftover`
  (`cleanup.rs:246`) then adopts the op.

Interactions with the chosen fix:

* The sweep is a new write whose `COMMIT` can be lost; that shows up as `Unknown`, and both
  outcomes are legal (§4.2). Do not re-read to "find out" (no refresh rule).
* `#776` covers **compaction ops only**, and only once their `gc_op` exists. A
  mount/init/merge/removal row has no `backend_start` and cannot use the guard; a compaction
  intent orphaned after `gc_register` and before the `gc_op` write (`run.rs:314` precedes
  Phase M) has no recorded owner tuple either. That asymmetry is why the Branch-scoped
  operator path is the only escape for the mount/init/merge/removal kinds, and why a
  `gc_op`-less orphan compaction has no **dedicated** clearer — a provable one is adopted by
  the next registration's tx1 only if that registration commits, and a foreign or uncertain
  one has **no shipped clearer at all**: `store.repair_mount_holders` lists no compaction row
  and needs a Branch name (`:192-214`, `:138`), so it cannot reach a store-scope compaction
  row either, and only the runbook-forbidden direct edit could (§3.3). Option C1 closes it
  by writing the same evidence into `gc_intent` (in a new column, not the now-used
  `evidence`, §5.4).
* The `#776` terminate path must never be pointed at a *live mount's* backend: the guard is
  "still holds the exclusive Store key", and a mount holds the Store key *shared*.
  `store_key_held_by`'s query filters `granted` per `(classid, objid, pid)` without
  restricting the mode (`intents.rs:853-858`), so it returns true for a shared holder too —
  safe for "is my compaction owner alive", but it must not be reused verbatim as "this mount
  owner is dead" (that direction needs `pg_stat_activity`, i.e. C1).

### 7.2 `#768` the lane

* A `Mode::Write` transaction takes the `store_lane` row `FOR UPDATE` in its `BEGIN` batch
  (`backend/postgresql/session/profile.rs:50-63`, `:98`;
  `docs/architecture/engine/store/postgresql.md:5`); SQLite takes the writer admission per
  writable transaction (`backend/sqlite/session/transaction.rs:268-290`).
* A mount's own admission is `Mode::Admit` and deliberately never takes the lane
  (`transaction.rs:43-48,484`; `intents.rs:941-966`). The sweep is the same class — it
  writes only `gc_intent` — so it takes no lane either; a refused mount pays one short
  `BEGIN`/`COMMIT`, not a lane acquisition (§6.2.5).
* The sweep cannot rely on the advisory keys as its exclusion. A mount/init/merge holds
  only *shared* keys, so a same-kind retry's shared take succeeds alongside the sweep, and
  a `project.hide_path` sweep runs with none at all. `branch.remove`/`project.delete` are
  not keyless: their own intent is registered before the marker and released after it
  (`history/branch_remove.rs:37,62,65`, `data/project/delete/run.rs:596,621,639`), and a
  successful registration keeps that op's keys in the session (`intents.rs:977`,
  `connection.rs:575`), so they are held through the marker transaction and the sweep.
  Those keys still do not replace the tuple: `branch.remove` takes the project key
  *shared* (`advisory_keys`, `intents.rs:584-600`), so a project-scope Init/Merge retry
  can rewrite a scanned row alongside it (`all_branch.sql:8`, a project-scope row is in a
  Branch removal's conflict set). The guarantee is the sweep's `SELECT ... FOR UPDATE` lock
  on those rows plus the tuple the delete is conditioned on (§4.1, §6.2 item 1): the tuple
  alone is not enough on PostgreSQL, where a same-owner, same-millisecond re-registration
  can write a byte-identical row. A removal marker transaction takes the lane first and then
  *try*-locks its transaction-scoped keys (`removal.rs:35-53`), so no *key* wait is possible
  — but that says nothing about rows. The marker's `settle_dead` (`removal.rs:56-62`)
  deletes the same dead rows the sweep locks, in its own unordered order, so a sweep that
  takes no lane **can** deadlock with it (§6.2.1): `40P01` maps to `Busy`
  (`backend/postgresql/session/rows.rs:32-35`), the sweep still returns the original refusal
  and a concurrent live registration may see `Busy`. `ORDER BY op_id` is the sweep's own
  statement pin (§6.3 item 8(a)) and lives on its `_locked` key, never on the call's
  statement: a key resolves per backend at execution, so the call's key is also what the
  removal marker's `settle_dead` resolves (`removal.rs:58`), and overriding it would order
  the marker too (§6.2 item 1). The marker keeps reading the shipped text unordered, which
  is what makes the cycle reachable; two sweeps do not need the order to be kept apart —
  unordered, both read the one heap in the same order.

### 7.3 `#811` protocol

The V2 chaos harness is the reported detector and the eventual acceptance gate. It is absent
from this tree (§1.2); the protocol it implies — 3 hosts, one shared Store, per-seed kill and
restart, 20 seeds — is the only way to demonstrate the multi-process interleaving that the
unit tests model. The fix's acceptance therefore runs in two tiers: deterministic tests now,
chaos when the harness lands (with the kill-granularity caveat in §8.1).

### 7.4 `#748`

`#748` is not referenced anywhere in this tree (no source, test, doc or comment mentions it).
Given the task's framing it is the admission-guard work this code descends from; the two
design rules that must survive this fix are (a) an intent is a durable holder that a refusal
must never leak, and (b) "prove dead" never degrades to a guess. Both are restated in §4.1
and §4.3. **[open]** confirm the exact scope of `#748` against its issue text.

### 7.5 Frozen spec and runbook

* `core/docs/issues/project-41/LayerFS-GC-spec.md` §5.1 ("a provably dead, certain op is
  adopted", `:483-484`), §5.2 (advisory key kinds 1/2/3 and dead clients, `:629-639`).
* `core/docs/issues/project-41/gc-runbook.md` §2 (liveness from evidence, not the clock,
  `:40`), §3 (safe cleanup, `:71`), §6 (`:156`, the `store repair-mount-holders` command),
  §7 (`branch.remove` refusals, `:159`), §9 (D3 `none` rolls the mark transaction back,
  `:270`).
* Option A needs no amendment; Options C/E do (`#42` decision entry).

---

## 8. 未决问题

1. **Kill granularity of `#811` (highest risk).** Does the chaos kill a process inside a
   surviving namespace (a daemon restart in place), or a container/machine (new namespace,
   possibly new boot)? Option A only helps in the first case: in the second, no host can ever
   prove the row dead automatically, so 19/20 seeds would stay red and the fix would look
   ineffective. The harness must report, per leftover row, whether *any* host could prove it
   dead; the answer decides whether Option A alone is the right acceptance.
2. **Should the sweep run before or after the decision?** §6.2 chooses "on failure" for
   cost and fixes the *placement* (inside `register_separately`, before the unlock). The
   remaining choice is A vs A1: a reviewer may read the second write as the "no automatic
   retry" rule (`AGENTS.md` §4). The counter-argument (it persists a discovered side effect,
   never repeats the decision or the insert) must be settled in review, or A1 chosen instead
   if cost is not a concern.
3. **What to report when the sweep's `COMMIT` reply is lost?** The call is refused either
   way; reporting `Unknown` is more honest about the write, reporting the refusal is more
   useful. Recommendation: report the original refusal for a lost `COMMIT` (both outcomes
   are legal and the retry converges), but report `Unknown` when the sweep itself answers
   `Unknown`/`Stale`, so a genuinely broken session is not hidden behind a clean refusal.
   With `Mode::Admit` there is no lane `Busy`; the remaining refusal is a row-lock
   `lock_timeout` or a `40P01` deadlock from the sweep's locking read (both `Busy`,
   `backend/postgresql/session/rows.rs:32-35`), which is a deferral — the dead rows stay and
   the next refused call adopts them. Never count a `Busy` sweep as released, and never let
   a sweep `Busy` replace the original refusal: §6.3 item 8(b) is the test that separates
   them (the original `Unresolved` carries an `op`/`phase` detail, the sweep `Busy` an empty
   one — `lookup.rs:53,71`).
4. **`uncertain` + dead owner.** `settleable` excludes uncertain rows, so a dead host's
   uncertain row is not adopted automatically. It is settled by `store.repair_mount_holders
   settle [--force]` then `release` (§3.3). Is that the intended answer for the "dead-uncertain
   cell" (spec §5.1), or should the machine reconcile promote such rows by evidence? Not
   fixed by Option A either way.
5. **Is the shipped operator surface enough for a machine that will never return?**
   `store.repair_mount_holders` clears such a Branch-scope row manually, but not a
   store-scope compaction row or a branch-less project (§3.3). The automatic paths are
   `#776` for a dead compaction that recorded `gc_op`, and two owner/machine-scoped ones:
   `end_mount` releases a Workspace's mount intent on a forced `sandbox.remove`
   (`control/crates/layerfs-store/src/admin/route/mount_intents.rs:18-42`), and
   `reconcile_machine` settles the calling machine's intents when its new ordered incarnation
   proves them dead (`gc/admission/authority.rs:135-175`); on a shared Store that place proof
   is `Uncertain`, so it counts them instead of releasing them. Should reconcile also
   *report* the foreign/uncertain residue it cannot release, so it is visible without a
   refusal?
6. **Owner evidence is optional.** `gc_register` accepts an intent with no `owner_runtime`/
   `owner_boot`; such a row is live forever (`owner_dead` returns false). Should registration
   refuse an intent without owner evidence (forcing every caller through `owner_tokens`), or
   record it as "unsettleable" so `store.status` can name it?
7. **Scope of the sweep in `register_separately`.** Running it for *every* failure (including
   `Missing`/`Integrity`/`Conflict`) is harmless but noisy; restricting it to the three
   admission refusals loses the `validate_mount`-fails-after-a-settle case (which cannot
   happen today, because `validate_mount` runs first). Pick one and assert it.
8. **`project.hide_path` has no own intent.** Its `admit()`'s intent is never inserted
   (`engine/crates/layerfs-store-service/src/families/project.rs:89-105`), so a sweep keyed
   on that intent still works (it is excluded by `op_id` only) but the call has no durable op
   to name in a refusal. Should the fix also give `hide_path` a pre-registered intent for
   symmetry with `branch.remove`, or leave it?
9. **SQLite compaction mark path.** `mark_for_compaction` (`gc/mark/objects.rs:289-322`)
   registers its intent inside `run_decided`, so a refusal still rolls back its adoptions;
   today the loss is one call for the registering process's own same-namespace row (§3.4;
   a foreign-namespace or `uncertain` row is permanent on SQLite too). Hoist the same sweep
   into the SQLite compact run's error path, or accept the delay? PostgreSQL compaction is
   already covered through `gc_register` (`backend/postgresql/compact/run.rs:314`); for a
   crash between that call and the `gc_op` write, which has no `#776` record (§3.3), the
   next registration's
   tx1 adopts the orphan when its owner is provable and that registration commits; a
   rolled-back tx1 leaves it to that call's sweep (§3.3).
10. **Admitted path's `op_id`-only delete (pre-existing, own issue).** `register_in` (`:532`)
   and `admit` (`removal.rs:56`) call `settle_dead`, which judges the *scanned* owner tokens
   and deletes through `release_in` (`:405`, `:773-776`) by `op_id` alone. On PostgreSQL
   `READ COMMITTED` a retry that UPSERTs that `op_id` (`insert.sql:10-24`) between the scan
   and the delete loses its live row when tx1 commits, and the shared advisory keys do not
   exclude a same-kind retry (§4.1). No §6.3 case sees it (item 5 drives only the sweep).
   Option A leaves tx1 untouched, so this needs its own issue and fix — most plausibly the
   same locking read (`SELECT … FOR UPDATE`) plus a tuple delete inside `register_in`/`admit`
   — unless review decides to fold it into this one; the presence of the sweep must not be
   read as closing it.

11. **Where the six `_locked` texts are generated.** §6.3 item 13 requires one template and
   build-time generation, not where it runs: a `build.rs` in `layerfs-persistence` rendering
   into `OUT_DIR` (then `statements.rs`'s `include_str!` reads the generated file, nothing is
   committed, and the "no other copy" scan has no `_locked` file to accept) or a
   checked-in generator under `tools/` whose six outputs are committed and verified by a
   regeneration diff in CI (then the files are in the tree, `include_str!` reads them, and
   the scan accepts exactly those six paths). The first cannot go stale but hides the SQL
   from review; the second keeps
   `sql/**/gc/intent_scope/*_locked.sql` diffable like the plain texts, at the cost of a
   generation step that must run in the same commit as the template. Recommendation: the
   committed form plus a `tools` regeneration check, because 8(a) already pins the shipped
   texts by identity and review reads them; either way the acceptance is `8a/cross_variant`
   and the texts' bytes do not change.
12. **Batch size, max cap, and the loop's progress rule.** §6.3 item 14 requires the lock to
   be bounded but not the numbers: a fixed batch size (recommended — the sweep is a failure
   path, not a Store-wide reaper) or one derived from the Store's row count; a separate
   `Store`-scope cap, since a Store-scope scan sees every Branch's rows; and what the cap
   counts (candidates examined, or rows it caused to be left). Exceeding it leaves the rest
   as `left(too-many)` with the original refusal — item 14 fixes that shape, not a different
   error, because the caller's refusal is already the answer and the sweep is best-effort.
   The progress rule (keyset by `op_id` vs an in-memory skip list) is part of item 14's
   acceptance, not a free choice: a batch that re-selects its own 0-released row never
   terminates.
13. **The deferred debt is invisible until something counts it.** On `Busy`/`Unknown` the
   rows left are adopted only by the next refused call (§8 item 3); if no refusal follows,
   nothing names them and §8 item 5's operator question has no data. §6.3 item 15 requires
   the `gc_debt_rows` counter and the line on the leave path. Open: whether the counter is
   process-local only or also a gauge `store.status` reports (the natural home for §8 item
   5's "report the residue"), and whether a periodic reclaim — a background sweep, or a
   `store.status`-driven one — is the follow-up that closes the "never refused again" case.
   Recommendation: counter and line now, a separate issue for the reclaim; Option A's
   acceptance must not wait for it.

---

Evidence re-checked read-only at head `1da06e6ba` (2026-12-01): admission
`register`/`register_separately`/`register_in`/`settle_dead`/`classify`/`owner_dead` at
`gc/admission/intents.rs:934`/`:951`/`:522`/`:395`/`:419`/`:348`; `settleable`/`liveness` at
`gc/admission/place.rs:210`/`:170`; the PostgreSQL mount one-message attempt at
`gc/admission/mount.rs:57-143`; `removal.rs:20-67` (PG pre-scan before any delete) and marker
writes `:97`/`:142`/`:149-242`; both session rollback arms
(`backend/postgresql/session/transaction.rs:657-664`,
`backend/sqlite/session/transaction.rs:405-425`); the 13-call `store` table
(`api/crates/layerfs-api/src/families/store/mod.rs:15-30`, including
`repair_mount_holders` at `:28`, surface test `api/crates/layerfs-api/tests/calls/gc.rs:867`);
`tests/gc/admission.rs:468,582,628,824,893` and `tests/postgresql_gc/fence.rs:1102` (the
latter vacuous on `boot:0`, §1.5); no `chaos811` harness anywhere in the tree.

Round 2 re-checked `release.sql:3` and `insert.sql:10-24` (delete by `op_id`, UPSERT the
same `op_id`), `advisory_keys`/`release_in` at `intents.rs:584`/`:773`, `Mode::Admit`'s
documented write class (`transaction.rs:43-48`, arms `:479`/`:484`), `internals.rs:1-4,212`,
`history/gc_admission.rs:116-130`, `place.rs:87-89,92-116`, the repair call's Branch scope
(`repair_mount_holders.rs:138,192-241`), and `#776`'s `cleanup.rs:118-151,246` against
`compact/run.rs:314`.

Round 3 re-checked the nullable `gc_intent` columns
(`sql/sqlite/schema/gc.sql:34,47-48,55-56`), `place_evidence` (`bindings.rs:63-72`),
`dead_mount` without `.authorized()` (`tests/gc/admission.rs:453-464`), the mount
constructor with `PlaceAuthority::default()` (`history/gc_admission.rs:263-286`,
`workspace/bind/run.rs:198`), the UPSERT's `updated_ms` refresh (`insert.sql:22`) and
`gc_mark_uncertain` (`uncertain.sql:2`), the real retry's `op:<id>` boot suffix
(`history/gc_admission.rs:242-248,271`), the own-intent registration lifetime
(`history/branch_remove.rs:37,62,65`, `data/project/delete/run.rs:596,621,639`) with
`session.hold_op` (`intents.rs:977`, `connection.rs:575`), and `provider.write`'s
`Mode::Write` (`history/statement/transaction.rs:71`) against `profile.rs:98`.

Round 4 re-checked `ops_branch.sql:6`/`ops_project.sql:6` and
`conflicts_for`/`scope_conflicts` (`intents.rs:452-465,467-503`), `classify` (`:419-441`),
`now_ms` (`:92-98`) against `insert.sql:12-22` and `release_in` (`:773-776`), `Mode::Admit`'s
arm (`transaction.rs:484`) against `publish_begin` (`profile.rs:86-93`) with no verb
allowlist, `advisory_keys` (`:584`) and `session_lock`/`session_lock_refusal`
(`advisory.rs:58-137,142-190`) against `register_separately` (`:951-996`) and
`branch_remove.rs:37`, and the `conflicts_for` merge pruning (`:452-465`) for the §6.3
item 7 fixture.

Round 5 re-checked the ordered-read assumption against `conflicts_for`
(`intents.rs:452-465`) and the `intent_scope` SQL (no `ORDER BY`), `register_in`'s
`settle_dead` + `UPSERT` (`:532-570`, `insert.sql:10-24`), the marker's `settle_dead` and
its key try-lock (`removal.rs:35-62`), the `40P01` → `Busy` mapping
(`backend/postgresql/session/rows.rs:32-35`), `all_store`
(`sql/sqlite/gc/intent_scope/all_store.sql`) and the compaction claim lifetime
(`advisory_keys`, `intents.rs:584-600`; `backend/postgresql/compact/run.rs:289-322`), and
the two-session/round-trip precedents (`tests/postgresql_gc/fence.rs:1049-1080`,
`tests/support/verify/round_trips.rs:709-731`).

Round 7 re-checked both conflict texts (`ops_branch.sql`/`ops_project.sql`: plain scans, no
`ORDER BY`), `now_ms` and the UPSERT's stamp (`intents.rs:92-98`, `insert.sql:10,22`),
`schema.admin()` (`tests/support/pg/connection.rs:66-72`), `conninfo::with_option`
(`tests/support/pg/conninfo.rs:9`), the `fence.rs:1018-1043` wait-polling pattern and
PostgreSQL 17's lock-wait path (the version the suite runs,
`docs/architecture/engine/store/testing.md:143`, `store-ext4.yml:144`; the path is
unchanged from 15: `heapam.c` takes the tuple lock before an `XactLockTableWait`; `proc.c`
arms one `DEADLOCK_TIMEOUT` per wait and `CheckDeadLock` aborts the process that detects
the cycle), which is why §6.3 item 8(b) pins the victim with a per-session
`deadlock_timeout` rather than a sleep.

Round 8 re-checked `Schema`'s single `url` (`tests/support/pg/connection.rs:33-73`: one
url for `selection()`/`create`/`open`/`admin`), the two-session precedent
(`tests/postgresql_gc/fence.rs:1054-1080`), `conninfo::with_option`
(`tests/support/pg/conninfo.rs:9`), the test-installed trigger precedent (`fence.rs:114-125`),
`settle_dead`'s per-row delete and the marker's heap-order scan
(`gc/admission/intents.rs:403-412`, `release.sql:3`, `all_branch.sql` no `ORDER BY`),
`statements::statement`'s `include_str!` dispatch
(`backend/postgresql/history/statements.rs:11-41`), `gc_intent`'s primary key
(`sql/postgresql/schema/gc.sql:27`; `sql/sqlite/schema/gc.sql:34`), the UPSERT's member set
(`insert.sql:12-22`), and libtest's default threading
(`tools/ci/test_store_ext4.sh:299-303`).

Round 9 re-checked PostgreSQL 17's deadlock timer (the version the suite runs; one
`DEADLOCK_TIMEOUT` per lock wait, `CheckDeadLock` aborting the detector) against the 8(b)
barrier's own timing, `gc_intent`'s heap order against `ORDER BY op_id` in 8(b)'s
19/21/20 fixture, and `run_module`'s default libtest threads
(`tools/ci/test_store_ext4.sh:299-303`, no `--test-threads=1`), which is why the victim is
pinned by arming margin and the deadlock counter is a message.

Round 10 re-checked the deadlock timer against the version the suite runs — PostgreSQL 17
(`docs/architecture/engine/store/testing.md:143`, `store-ext4.yml:144`); `proc.c` keeps the
15 path (`ProcSleep` arms one `DEADLOCK_TIMEOUT` per wait, `CheckDeadLock` aborts the
detector), so 8(b)'s one-check-per-wait premise is anchored to 17 — and re-checked the
`shared_store` gating in `owner_dead` (`gc/admission/intents.rs:368-377`), the place
downgrade (`place.rs:187`), `Schema::admin()`'s single `url`
(`tests/support/pg/connection.rs:67-72`), and `conninfo::with_option`'s keyword form
(`tests/support/pg/conninfo.rs:9`).

## 收敛记录（最终）

- **选定设计：** Option A —— 拒绝的注册自付其自己的 adoption（refusal persists its own adoption）。
- **验证：** 模型 `formal/814` `check.py --all` 68/68，78 emitted labels，2,378 states；SQL plan = 8 statements（6 `_locked` + 2 `release_tuple`），无 DDL。
- **冻结头：** `issue-814` @ `12d7996c`；实现头 `impl-814` @ `121d388a`。
- **残留（§8）：** PG 两半 NOT_RUN（无 `LAYERFS_TEST_POSTGRES_URL`）；bounded scan 在完整不可 settle 页上 defer；既有 fmt drift（pre-existing）。

## 形式模型

本设计的显式状态模型 **v5**（`model.py` + `check.py`，BFS 去重、最短反例）在
`docs/issues/2.0-mine/formal/814/`。v4 修正了 `returned`、marker 失败和 I9 三处
relabel；v5 修正评审指出的两处：**fix A**——`register_in` 在 `settle_dead` 之前
校验 Branch-scope intent 的 Branch 与 stack 是否 live，否则拒绝
`Missing(Branch)`/`Missing(LayerStack)`，并新增 **I10**（case 59 拒绝、case 60
无校验变体写入 detached row）；**`admit_ran` gate**——每个 removal wrapper
（`remove_branch`/`delete_stack`/`remove_path`）只在 admission 真正运行后扫描，
`delete_stack` 的 slot 不再是 gate，registration 的 `validate_scope` 拒绝同样不
扫描（I5，cases 23/24/61–64）。I9 仍是 pair 规则，不是 gate；65–67 表明
admission 之后重新出现的 retry 由 `FOR UPDATE` 锁和 tuple 保留，不由 I9 兜底。
68 个配置全部匹配，共 **2 378** 个可达状态（**3 330** 个迁移），最大单配置
199 个状态。37/40 仍是 §8 item 3 接受的 I2 deferral；38 不变；39 是 keyed
sweep 自行付款的唯一变体；42/24/43/62/64 由 I9 检查。**§6.2.6 的 detached-row
引理不再是“实现未验证义务”**：I10 把 `register_in` 的拒绝变成代码形状义务，
case 59/60 分别给出不可达与可达的对照；仍无 schema FK，因此 §6.3 item 11 的
store 级 fixture（`11/branch_register_refused_*`、`11/name_reuse_detached_pg`）
是真实 Store 上的见证。`hide_path` key 仍不需要（§8 item 3 接受该 deferral）。
动作到代码的映射见 `mapping.md`，逐项修复见 `CHANGES-v5.md`。
