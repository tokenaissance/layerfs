# Action → code map (v5)

Every model action below is one statement of the call under test or of a
concurrent transaction.  Paths are relative to the repository root and name
**functions only** (no line numbers), because line numbers move.  **shipped**
means the member is in this tree (`e397e570` + c2–c8); **new** means the
dossier's §6.2/§6.3 proposal and not in this tree.

v1 listed `A:epoch…` as an action although `model.py` never emitted it; v2
deleted that phantom anchor; v3 drove the seven entries v2 left *modelled, not
exercised*; v4 added `M:abort`/`M:marker-refuse` and I9.  **v5** adds the
Branch-scope registration validation (`A:validate`, `A:validate-ok`,
`A:validate-refuse`) and the pre-admission refusals (`A:lookup-refuse`,
`A:precheck-refuse`); the `--audit-labels` run reports **78** emitted actions
and no unexercised entry.  `check.py --all --audit-labels` fails if an emitted
action has no entry here.

## 1. State variables

| Model state | Source of truth | Abstraction |
|---|---|---|
| `Row.op_id` | `gc_intent.op_id` (16-byte primary key) | integer |
| `Row.kind`, `Row.scope` | `gc_intent.kind`, `scope_kind` | one Store / project / Branch / sibling Branch (`branch-other`) / detached Branch (`branch-detached`: the `branch` row is gone, so only `project = $2` matches it).  Under fix A no writer produces the detached scope (I10); it is reachable only with `validate_branch=False` (case 60) |
| `Row.state`, `Row.uncertain` | `gc_intent.state`, `uncertain` | `live` / `uncertain` / `done`, 0/1 |
| `Row.runtime`, `Row.boot` | `gc_intent.owner_runtime`, `owner_boot` | owner tokens, or NULL |
| `Row.evidence` | `gc_intent.evidence` | NULL or text; `place_evidence` returns `None` with no place tokens |
| `Row.updated_ms` | `gc_intent.updated_ms` | integer millisecond stamp |
| `Row.dead` | `OwnerView::owner_dead` / `PlaceView::settleable` | a fixed per-scenario proof; the liveness algorithm is not the subject |
| `Row.live` | not a column | whether the operation really is live; the tuple CAS cannot see it |
| `Row.version` | not a column | bumped by every committed write; the model's stand-in for the row the CAS judged |
| `Row.heap` | physical row order | `settle_dead`'s scan has no `ORDER BY` (`all_branch.sql`) |
| `locks` | PostgreSQL row locks | `SELECT … FOR UPDATE` (sweep) and implicit `DELETE`/UPSERT locks |
| `keys` | PostgreSQL advisory keys | one shared/exclusive key per scope; `gc/admission/advisory.rs::session_lock` |
| `lane` | `store_lane` (`Mode::Write`, `profile.rs`) | one exclusive owner; `Mode::Admit` never takes it |
| `txs` | one transaction each | A, B, S, M, MS, RL, REL |
| `deleted` | committed row deletions | `(op_id, by, judged_version, actual_version)` — the audit I2(c) uses |
| `Tx.refusal`, `Tx.error` | the call's `Err` | the original refusal and what the caller finally reports |
| `Tx.result`, `Tx.released` | the sweep's outcome | `committed` / `busy` / `unknown`; the `RETURNING op_id` row count |
| `Tx.slot` | `delete_stack`'s outer `Option` | the pair store: `None` before `stack_deleted_ms`/`layer_stack` succeed, `Some` when the pair can be built; **not** the sweep gate |
| `Tx.admit_ran` | the wrapper's `admit_ran` flag | false until the pre-admission reads pass and the pair is known; the sweep runs only when true (I5) |
| `Tx.pair` | the `(statement, params)` the sweep ran | `slot` (the admission's pair) or `rederived` (rebuilt from the call's intent — the §6.2 item 2 error; `$2` is NULL for the shipped intent); expected `none` when `admit_ran` is false |
| `returned` | the call's return | A aborted, the sweep final when `admit_ran`, and the caller's own release committed when it pre-registered an intent; **I2/I7 are judged here** |
| `done` | quiescence | true only once A has committed, or `returned` and **every caller that started** (A, B, M, S) plus REL have finished; liveness and trace selection only |
| `markers`, `epochs`, `kept` | `branch_retired`, `layer_stack_retired`, `path_removed`, `project_epoch`, `kept_node` | attribution to the transaction that committed them |

## 2. Per-call-path configuration the model uses

| Call path | A's kind / scope | A's scan | A's session keys | A's lane | Plan sweep | Model cases |
|---|---|---|---|---|---|---|
| registration (merge) | merge / project | `ops_project` | project shared | yes (`Mode::Write`) | after `run_turn` `Err`, before `session_unlock`, `_locked` scan | 03, 04 |
| registration (Removal intent) | removal / Branch | `all_branch` | project shared + Branch exclusive | yes | same | 44–47 |
| registration (`store.compact`) | compaction / Store | `all_store` | Store exclusive | yes | same | 48, 49 |
| registration (`insert.sql` no row) | merge / project | `ops_project` | project shared | yes | same | 20, 21 |
| Branch-scope registration (fix A) | removal / Branch | `all_branch` | project shared + Branch exclusive | yes | **no sweep on a `validate_scope` refusal**; `admit_ran` false | 59, 60 |
| mount registration (admitted tx1) | mount / Branch | `ops_branch` | project shared + Branch shared | **no** (`Mode::Admit`) | not a sweep site | 01, 01b, 02, 22, 53–55 |
| `branch.remove` | removal / Branch | `all_branch` | project shared + Branch exclusive (own intent) | yes | whole-marker wrap, only after `admit_ran` | 25–29, 58, 65–67 |
| `branch.remove`, pre-scan passes | removal / Branch | `all_branch` (dead rows only) | project shared + Branch exclusive | yes | whole-marker wrap; the marker write refuses (`Busy`) | 51, 52 |
| `branch.remove`, pre-admission Missing | removal / Branch | — | project shared + Branch exclusive | yes | **must not** (`admit_ran` false after `branch::branch`) | 61, 62 |
| `project.delete` | removal / project | `all_project`, pair = the **slot's** `Some(record.name)` | project exclusive (own intent) | yes | whole-marker wrap, only after `admit_ran` | 30–33, 41 |
| `project.delete`, re-derived pair | removal / project | `all_project`, `$2` NULL | project exclusive | yes | the §6.2 item 2 error (mutant) | 42, 43 |
| `project.delete` early return | removal / project | — | project exclusive | yes | **must not** (no admission); a re-derived sweep is the 24 mutant | 23, 24 |
| `project.hide_path` (SQLite epoch) | removal / project | `all_project` | **none** (xact-scoped only) | yes | whole-marker wrap after `epoch-fail` | 34–36 |
| `project.hide_path` (deadlock) | removal / project | `all_project` | **none** (plan) / project exclusive (sensitivity key) | yes | after pre-scan refuse; keyless sweep | 37–40, 50, 56, 57 |
| `project.hide_path`, pre-admission Missing | removal / project | — | none | yes | **must not** (`admit_ran` false after `layer_stack`) | 63, 64 |

## 3. The call under test (A)

| Action | Function path | Semantics | Status | Cases |
|---|---|---|---|---|
| `A:begin` | `gc/admission/intents.rs::register` → `register_separately`; `removal::admit` entry; `families/project::hide_path` → `history::gc_remove_path` | take the call's keys (`advisory_keys`), and `store_lane` if `Mode::Write`, then begin | shipped | all A cases |
| `A:scan` | `intents::conflicts_for` → `scope_conflicts` → `query`; `removal::admit` (`query(statement, scope)`) | capture the conflict list (`ops_*` / `all_*`, `state <> 'done'`, `op_id <> $3`, the `project = $2` arm) | shipped | all A cases |
| `A:prescan-refuse` | `removal.rs::admit` PostgreSQL pre-scan | refuse before any delete when one row is not `settleable` | shipped | 27–33, 37–40, 41–43, 56 |
| `A:prescan-pass` | `removal.rs::admit` PostgreSQL pre-scan (dead rows only) | pass and let `settle_dead` run | shipped | **51, 52** (v3) |
| `A:settle` | `intents.rs::settle_dead` → `release_in` | delete a judged-dead row **by `op_id` only** (`release.sql`) | shipped | 03, 25, 34, 44, … |
| `A:keep` | `settle_dead`'s kept set → `classify` | a non-settleable row stays and is reported | shipped | 03, 04 |
| `A:refuse` | `classify` → the caller's `Err`; backend rollback | discard the staged insert / marker / adoptions | shipped | 04, 06, 26, … |
| `A:marker` | `removal.rs::remove_branch` / `delete_stack` / `remove_path` marker entry | the marker transaction's marker/epoch stage | shipped | 25, 34, 51 |
| `A:marker-write` | `removal.rs::remove_path` → `paths::mark` (`path_removed`); `graph/removal::mark_branch_removed`; `graph/layerstack::mark_stack_deleted` | write the marker | shipped | 34, 36, 51 |
| `A:epoch-fail` | `removal.rs::remove_path` → `paths_advance_epoch` returns 0 | SQLite post-marker epoch refusal (`:229-233`); abort discards marker + adoption | shipped | 34, 35, 36 |
| `A:marker-refuse` | `graph/removal::mark_branch_removed` / `graph/layerstack::mark_stack_deleted`: `RETIRE_INSERT` returns 0 → `HistoryError::Busy` | a marker write that refuses **after** `admit` adopted a dead row | shipped | **51, 52** (v3) |
| `A:insert` / `A:insert-intent` | `intents.rs::register_in` → `INSERT … ON CONFLICT(op_id) DO UPDATE` (`insert.sql`) | insert the call's own intent | shipped | 20, 22, 44, 48 |
| `A:no-row-refusal` | `register_in`'s `written == 0` → `Conflict("gc intent op released as done")` | `insert.sql`'s `WHERE state <> 'done'` returns no row; the call refuses *after* the settle | shipped | 20, 21 |
| `A:commit` | `provider.write` / `session.run_turn` commit | apply the write set | shipped | 25, 44, 48 |
| `A:early-retired` | `removal::delete_stack` early `Retired`/`Absent` | the Option slot stays `None`, `admit_ran` stays false; no `admit`, no sweep | shipped | 23, 24 |
| `A:validate` | `intents.rs::register_in` → `validate_scope` (fix A) | Branch-scope registration: read `branch::branch` and its stack before `settle_dead`; `admit_ran` still false | **new** | 59, 60 |
| `A:validate-ok` | `validate_scope` passes | Branch and stack live; proceed to the conflict scan with `admit_ran=true` | **new** | 60 |
| `A:validate-refuse` | `validate_scope` → `Missing(Branch)`/`Missing(LayerStack)` | no scan, no settle, no insert, no sweep; the detached row is not created | **new** | 59 |
| `A:lookup-refuse` | `removal::remove_branch` → `branch::branch` before `admit` | `Missing(Branch)`; no admission pair, so no sweep (`admit_ran` false) | shipped | 61, 62 |
| `A:precheck-refuse` | `removal::remove_path` → `layer_stack` before `admit` | `Missing(LayerStack)`; no admission pair, so no sweep (`admit_ran` false) | shipped | 63, 64 |
| ~~`A:epoch…`~~ | — | **deleted phantom** (v1): no action emitted it | — | — |

## 4. The concurrent retry (B)

B runs the real `register_in`: scan, `settle_dead` (its own `release_in`
delete), then the INSERT.  v2's `_b_enabled` pre-filtered on "a live row would
make B refuse", so B could only start once its whole scan was settleable and
`B:keep`/`B:refuse` never fired; v3 gates only B's **start**, and B's own
transitions decide.

| Action | Function path | Semantics | Status | Cases |
|---|---|---|---|---|
| `B:begin` | `intents.rs::register_separately` (second session) | take project shared, lane | shipped | 01, 10, 22, 53–55 |
| `B:scan` | `conflicts_for` (second session) | capture B's conflict list | shipped | 01, 10, 22 |
| `B:settle` | `settle_dead` → `release_in` (second session) | **third-party `op_id` delete** B performs before its INSERT; I1 checks it | shipped | 22, 53, 55 |
| `B:keep` | `settle_dead` kept set | B keeps a live or uncertain row | shipped | **53, 54** (v3) |
| `B:refuse` | `classify` + rollback (second session) | B refuses on its kept set | shipped | **53, 54** (v3) |
| `B:insert` / `B:insert-intent` | `insert.sql` (`ON CONFLICT(op_id) DO UPDATE`) | retry the same `op_id` (`new_owner`: new runtime/stamp; `same_ms`: byte-identical tuple) | shipped | 01, 01b, 10–13, 22 |
| `B:no-row-refusal` | `register_in` `written == 0` | B's own done-row refusal | shipped | **55** (v3) |
| `B:commit` | backend commit | make B's row visible | shipped | 01, 10, 22 |

## 5. The failure-path sweep (S) — **new**

| Action | Function path | Semantics | Status | Cases |
|---|---|---|---|---|
| `S:scan` | §6.2 item 1: the call's `(statement, params)` mapped to the PostgreSQL `gc_intent_{ops,all}_{branch,project,store}_locked` sibling (`backend/postgresql/history/statements.rs::statement`), `ORDER BY op_id` | capture the conflict set with the **pair the admission ran** (`Tx.pair`); I5 requires `admit_ran`, and I9 requires this to be that pair — with no admission there is no pair at all | **new** | 03, 24, 37, 39, 41, 42, 43, 62, 64 |
| `S:lock` / `S:lock-gone` | `SELECT … FOR UPDATE ORDER BY op_id` | take the row lock before judging; a retry then waits | **new** (PostgreSQL) | 37, 39 |
| `S:judged` / `S:judge` | `place::PlaceView::for_intent` → `settleable` / `liveness` | same predicate as `settle_dead`; the caller's own place is the fallback | **new** | 03, 39 |
| `S:release` / `S:keep` | §6.2 item 1: `settle_dead_tuple` → `gc_intent_release_tuple` (`sql/{sqlite,postgresql}/gc/intent/release_tuple.sql`), `IS` / `IS NOT DISTINCT FROM`, `state <> 'done' AND uncertain = 0` / `NOT uncertain`, `RETURNING op_id` | delete only the judged tuple; row count 0 = changed, keep it | **new** | release/keep: 03, 07 |
| `S:gone` | same applier | the judged row is already gone (a concurrent settler committed first) | **new** | **57** (v3) |
| `S:commit` | `provider.write` (SQLite) / `session.run_turn(Mode::Admit, …)` (PostgreSQL) | commit the adoptions; one short transaction, no lane | **new** | 03, 39, 44 |
| `S:busy` | `40P01` / `lock_timeout` → `Busy` (`backend/postgresql/session/rows.rs`) | deferral: return the original refusal; dead rows stay | **new** | 17, 18, 37 |
| `S:unknown` | `Unknown` / `Stale` from the sweep | escalate the reply to `Unknown` | **new** | 19 |

## 6. The concurrent removal marker (M)

| Action | Function path | Semantics | Status | Cases |
|---|---|---|---|---|
| `M:prescan-pass` | `removal.rs::admit` PostgreSQL pre-scan | pass when every scanned row is settleable | shipped | 37–40 |
| `M:prescan-refuse` | same | refuse before any delete when a scanned row is not settleable | shipped | **56** (v3) |
| `M:settle` / `M:settle-gone` | `removal.rs::admit` → `settle_dead` → `release_in` | delete dead rows by `op_id`, in heap order, no `ORDER BY` | shipped | 37, 38, 57 |
| `M:marker` / `M:commit` | `removal::remove_branch` (`mark_branch_removed`) | write the marker and commit; **only this schedule** finishes a deadlock victim's deletes | shipped | 37, 38, 39, 40, 57 |
| `M:abort` | the marker transaction aborts after `admit` settled (crash) | roll back the staged deletes; the victim's debt is not paid | shipped | 37, 39, 40 |
| `M:marker-refuse` | `mark_branch_removed` / `mark_stack_deleted`: `RETIRE_INSERT` returns 0 -> `HistoryError::Busy` | the whole marker transaction rolls back, including its settles; the same write that refuses A in 51/52 | shipped | 37, 40 |

M is the concurrent `gc_remove_branch` on a Branch **B ≠ K** in case 37–40:
its `all_branch` scan does not see the uncertain mount on Branch K, so it
reaches `settle_dead` over the two dead project-scope Merges.  Case 56 adds a
live Branch-scope row *inside* that scan, so M's own pre-scan refuses.

## 7. Operator / owner transactions

| Action | Function path | Semantics | Status | Cases |
|---|---|---|---|---|
| `MS:mark` / `MS:commit` | `intents.rs::mark_uncertain` → `uncertain_in` (`uncertain.sql`) | rewrite `state`, `uncertain`, `updated_ms`; same-ms stamp | shipped | 08, 09, 54 |
| `RL:release` / `RL:commit` | `release_in` / `gc_release` | the live holder's own release | shipped | 03, 10 |
| `REL:release` / `REL:commit` | `history/gc_admission.rs::release_or_mark` → `catalog::gc_release` | the refused removal's caller releases its pre-registered intent | shipped | 25, 29 |
| `REL:none` | same | own intent already gone (`done`) | shipped | **58** (v3) |
| `DEADLOCK:abort` | `40P01` → `Busy`; victim rollback | abort the pinned victim, release its locks; if S, result `busy` | shipped (PostgreSQL) | 37, 38, 40 |

## 8. Scenarios and their profiles

| Scenario | A | A's scan | A's keys | Purpose |
|---|---|---|---|---|
| `admit_window` | mount registration (`Mode::Admit`) | `ops_branch` | project shared + Branch shared | shipped tx1 `op_id` window; plan does not close it |
| `refusal` | merge registration | `ops_project` | project shared | the #814 refusal + plan sweep; tuple/flags/lane/error/count mutants |
| `own_done` | merge registration | `ops_project` | project shared | `insert.sql` no-row refusal after a settle |
| `b_settles` | mount registration admitted | `ops_branch` | project shared + Branch shared | B's own `settle_dead` delete before its INSERT; `b_conflict="live"` and `b_done_row=True` drive `B:keep`/`B:refuse`/`B:no-row-refusal` |
| `removal_registration` | Removal intent, Branch | `all_branch` | project shared + Branch exclusive | the plan's PG-permanent item-3 shape |
| `branch_remove` | `branch.remove` | `all_branch` | project shared + Branch exclusive | own intent + whole-marker wrap; `own_intent_done=True` drives `REL:none` |
| `branch_remove_prescan` | `branch.remove`, dead rows only | `all_branch` | project shared + Branch exclusive | `A:prescan-pass` then `A:marker-refuse` (v3) |
| `delete_stack` | `project.delete` | `all_project` (slot pair) | project exclusive | `hold_project=false`, Option slot; `detached_dead=True` adds the `$2`-only row |
| `delete_stack_early` | `project.delete` early return | — | project exclusive | slot `None`; sweep must not run; a re-derived pair is the 24 mutant |
| `hide_path_epoch` | `remove_path` (SQLite) | `all_project` | none | `path_removed` then epoch refusal (I2(b)) |
| `hide_path_deadlock` | `remove_path` | `all_project` | none / project key (sensitivity) | keyless sweep vs removal marker; `m_conflict=True` drives `M:prescan-refuse`; `m_fail="maybe"` explores M's marker refusal and abort after settle; `lock=False, heap_order="forward"` drives `S:gone` |
| `branch_register_retired` | Removal intent, Branch, retired Branch/stack | `all_branch` | project shared + Branch exclusive | fix A: `validate_scope` refuses before the scan (59); `validate_branch=False` inserts the detached row (60) |
| `branch_remove_missing` | `branch.remove`, Branch lookup fails | — | project shared + Branch exclusive | pre-admission `Missing(Branch)`; `admit_ran` false (61); the any-`Err` sweep mutant (62) |
| `hide_path_missing` | `remove_path`, stack lookup fails | — | none | pre-admission `Missing(LayerStack)`; `admit_ran` false (63); the any-`Err` sweep mutant (64) |
| `store_compact` | compaction, Store | `all_store` | Store exclusive | Store-scope registration |

`ops_*` excludes `mount`; `*_branch` excludes a sibling Branch's Branch-scope
row and a detached one; `*_project` drops a detached Branch row when the pair's
`$2` is NULL (`project = $2` never matches) and reaches it when the pair names
the project; `all_store` is everything.  That is the whole scope reduction the
model needs.

## 9. Realizability of the counterexamples

| Case | Finding | Realizable? | Why |
|---|---|---|---|
| 01 / 01b | admitted tx1 `release_in` deletes a live retry | **yes** | a mount is `Mode::Admit` (no lane) and its shared project key is compatible with an Init retry (`Mode::Write`); PostgreSQL `READ COMMITTED`.  SQLite control 02 holds. |
| 13 | a sweep built on `release_in` does the same | **yes** | PostgreSQL without the row lock; a real new-owner retry changes the tuple, which `op_id` ignores. |
| 07 | tuple CAS with `col = $n` releases 0 rows for NULL `evidence` | **yes** | `PlaceAuthority::default()` records no place tokens (`bindings.rs`); `=` never matches NULL. |
| 10 | same-ms byte-identical retry defeated by the tuple CAS | **yes, not deterministically schedulable** | `insert.sql` binds `now_ms()` and rewrites the rest from the same intent; same process + same ms is byte-identical.  §4.1 is the lock's argument; a test can only pin the clock through a synthetic row. |
| 08 | a same-ms `gc_mark_uncertain` row deleted without the flags guard | **yes** (synthetic row) | one statement can share the millisecond. |
| 37 / 40 | sweep ↔ removal-marker `40P01`, sweep victim | **yes** | the plan's keyless `hide_path` sweep; the marker deletes in heap order, the sweep in `op_id` order.  At `returned` the sweep is `Busy` and rows 20/21 are still there: I2 is the §8 item 3 deferral.  M may commit, refuse its marker, or abort after settling; none is assumed. |
| 38 | the marker is the `40P01` victim | **yes** | the keyless sweep commits both dead rows before the call returns, so I2 holds; the abort is M's, not A's. |
| 39 | the keyed `hide_path` sweep does not deadlock | **yes, and the only self-paying variant** | an exclusive project key serialises the marker behind the sweep; the sweep commits its own adoption before `returned`, and M starts after A's keys are released with the rows already gone.  Not required by the plan because §8 item 3 accepts the deferral. |
| 41 / 42 / 43 / 24 | the admission pair vs a re-derived NULL pair | **fixed fixture** | the row the pair changes the answer for (a Branch intent whose `branch` row is gone) is writer-unreachable under fix A (59) and reachable in the validation mutant (60); 42 violates I9, 43 I2+I9, 24 I5+I9.  The lemma is §12. |
| 59 / 60 | fix A: Branch-scope registration refusal / optional validation mutant | **yes** | retire the stack, then register; 59 refuses `Missing(Branch)`, 60 inserts the detached row and I10 fires. |
| 61–64 | the sweep on a pre-admission `Missing` | **yes** | `branch::branch`/`layer_stack` refuse before `admit`, so `admit_ran` is false and no pair exists. |
| 65–67 | a retry reappearing after the scan | **yes** | `FOR UPDATE` + tuple keep it; 66 is the `op_id` mutant. |
| 51 / 52 | a PostgreSQL pre-scan that passes, then a marker write that refuses | **yes** | `RETIRE_INSERT` returning 0 is `Busy` (`graph/removal.rs`), reachable after `admit` adopted dead rows. |
| 53–58 | the seven previously undriven actions | **yes** | shipped code paths; they only needed fixtures. |
| 59 / 60 | fix A: the Branch-scope registration refuses / the mutant inserts the detached row | **yes** | retire the stack, then register; `validate_scope` returns `Missing(Branch)` in 59, and 60 is the same call with the validation removed |
| 61–64 | the sweep on a pre-admission `Missing` (the "sweep on any `Err`" error) | **yes** | `branch::branch` and `layer_stack` refuse before `admit`; `admit_ran` is false |
| 65–67 | a retry reappearing after the scan | **yes** | PostgreSQL row lock + tuple; 66 is the `op_id` mutant, 67 the no-lock/tuple control |
| 04/06/21/26/31/35/45/47/49/52 | the shipped rollback loses the adoption | **yes** | the current tree (`release_in` inside the refused transaction). |
| 03/05/09/11/12/20/22/23/25/27/30/32/34/39/44/46/48/50/51/53–58 | the plan as specified | **design target** | row lock + tuple + flags + keys; obligations hold. |

## 10. Proposed members the model exercises

These do not exist in this tree; they are exactly the dossier's §6.2 shape, so
a trace that mentions them is a test of the proposal, not of shipped code:

* the sweep and its placement inside `register_separately` / the removal
  wrappers (including the `delete_stack` `Option` slot and its named pair);
* `settle_dead_tuple`, `SweepRow`, `gc_intent_release_tuple`;
* the PostgreSQL `_locked` scan keys (`ORDER BY op_id`, `FOR UPDATE`, the
  appended `updated_ms` column) in `backend/postgresql/history/statements.rs`;
* the `internals` seam used by the Rust skeletons.

## 11. Deliberately not modelled (what the model is silent about)

The model is silent about these plan requirements; the README states them too:

* `mark_for_compaction`'s SQLite transaction (`gc/mark/objects.rs`): it aborts
  for a `none` decision, not a refusal; the plan leaves it alone (§6.1,
  §8.9).
* `register_mount`'s one-message admission: it never deletes; §6.2 item 3 says
  do not sweep it.  Only its tx1 window is modelled (`admit_window`).
* The `delete_stack` `hold_project` observability test (a one-session refusal
  is identical with either value, §6.3 item 11), and the slot's code-shape
  claim that the implementation fills it with the pair `admit` ran: the model
  refutes a re-derivation (42/43/24, I9) but cannot prove the implementation.
* The two-sweeps concurrency of §6.3 8(a) and the exact `_locked`/
  `release_tuple` SQL texts/parities: the model has one sweep at a time and
  abstracts the texts to the tuple predicate.
* Crash windows, lost `COMMIT` replies (`#776`), `store.repair_mount_holders`,
  options B/C/D/E, foreign-boot / foreign-namespace / uncertain rows as
  *permanent* residue (they are `dead=False` facts), and the real PostgreSQL
  server.
* A writer-reachable instance of the detached-Branch row that only
  `project = $2` matches.  Under fix A the model's `branch-detached` row is
  writer-unreachable (59) and reachable only with `validate_branch=False`
  (60); the §12 lemma is the code invariant, not a schema theorem.

## 12. The detached-Branch premise (fixed by v5, not assumed)

v4's lemma was that no shipped Branch-delete path removes a Branch named by a
live Branch-scope intent.  It missed the `branch.remove` read → register race
(§6.2.6): `project.delete` can commit `layer_stack_retired` between the name
read and the registration, the filtered lookup then makes the marker return
`Missing(Branch)`, a crash leaves the intent, and PostgreSQL compaction deletes
the Branch row while cleaning only compaction-kind intents.  v5's fix A makes
`register_in` refuse a Branch-scope intent unless the filtered `branch::branch`
lookup and its stack are live, before `settle_dead`; the registration's project
key (shared for Branch scope) excludes `project.delete`'s exclusive project key
until the insert commits, and a crashed intent is visible through
`all_project`'s Branch subquery until `project.delete`'s own registration
settles or refuses it.  Compaction's Store-exclusive key excludes a live
Branch-scope intent and its `all_store` registration settles a dead one.  The
model encodes the refusal as **I10** (59 holds, 60 violates), and the detached
row is writer-unreachable under the fix; `gc_intent` still has no FK to
`branch`, so §6.3 item 11's store fixtures are the real-store witness.  The
pair rule (I9) remains defense-in-depth, and the sweep gate is `admit_ran`
(I5), not I9.
