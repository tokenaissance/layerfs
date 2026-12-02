# v3 → v4: one row per reviewer finding

v3 was reviewed and found to be a **relabel, not a fix**, in three places.  v4
changes exactly those three and re-derives the verdicts they touch; it does not
re-derive the rest of v3.  `plan`/`tree`, I1, I3–I8, the tree verdicts, the
fixtures and the trace format are carried over unchanged.

| # | Severity | v3 defect | v4 fix | Evidence |
|---|---|---|---|---|
| 1 | HIGH | `mapping.md` defined `done` as "the call's return" and made it wait for A, B, M and S.  M is a **different call** (a concurrent `gc_remove_branch` on Branch B ≠ K) and B is a second-session retry; `removal::remove_path` waits for neither.  In case 37, 3 of 57 states have A aborted, S finished and op 20 still judged while M is active (`done=False`); the real return was skipped.  Re-running with v2's A-only `done` flips exactly 3/59 verdicts (37→I2, 40→I2, 38 unchanged).  Case 17 (`S:busy`) reports I2 for the same sweep outcome, so "loses the adoption" was a redefinition. | Add `returned = A aborted ∧ S finished ∧ REL` and judge I2 (and I7) there; keep `done` (every started caller final) for liveness/trace selection only.  The caller's reply and its key release are also final at `returned`, not at `done`. | 37/40 report **I2** at the 40P01 state (`returned=True`, `done=False`, rows 20/21 present); 38 is unchanged (the sweep commits before the call returns); 17 is still I2.  `37_*__I2.md`, `40_*__I2.md`. |
| 2 | HIGH | `step_m` had no failure after `M:prescan-pass`, while A has `A:marker-refuse` (`RETIRE_INSERT` 0 → `Busy`, 51/52).  M is the same `remove_branch` marker.  "The marker finishes the deletes" was an assumption; a marker refusal or crash after the 40P01 leaves both callers rolled back and the debt unpaid. | Model `M:marker-refuse` (the marker write refuses after committing nothing) and `M:abort` (a crash/abort after `settle_dead`, rolling back the staged deletes).  Cases 37/39/40 set `m_fail="maybe"`, so the transition relation explores M commit, M marker-refusal and M abort. | With `m_fail="marker-refuse"` (or `"abort"`) there is exactly one `done=True` state in 37 with rows 20/21 present, and it violates I2; the same holds for 40.  The §8 item 3 deferral is now the reason 37/40 report I2, not M's success.  See "Answers" below. |
| 3 | MEDIUM | The `$2`/`branch-detached` premise was asserted, not proved: op 23 (41/42) is a same-stack Branch row reached by `project = $2`, and §6.3 item 11's cited argument (`name_taken`) covers only cross-stack name collisions.  The needed lemma — a `branch` row disappears only with compaction's stack-wide delete (`delete_stack_batch`), not the test-only `remove_layerstack`, or with the GC prune, whose `kept_node` closure retains a Branch named by a live intent only while its stack is live (in a retired stack compaction's Store-exclusive key excludes it); `delete_stack`'s project key is transaction-scoped and I9 protects the sweep, not that key; `gc_intent` has no FK to `branch` — was nowhere stated.  On PG a re-derived sweep drops op 23 and I2(c) is vacuous (42 releases only op 1), so §6.2 item 2's pair rule had no witness. | State the detached-Branch lemma in the model's assumptions (README + `model.py` comment) and propose the exact dossier text below.  Add obligation **I9**: the sweep's scan must be the slot's pair — a `slot=None` early return has no pair, so a scan there is a violation, and a `rederived` pair against a `slot` admission is a violation.  Cases 24, 42 and 43 now violate I9. | 24 → I5+I9; 42 → **I9** (previously "holds (vacuous I2(c))", releasing only op 1); 43 → I2+I9; 41 still holds.  The pair rule is an **unverified obligation** on the implementation until the dossier states the lemma. |

## State space and matrix

`python3 check.py --all`: **59/59** cases match their expectation, **2 124**
reachable states in total (**2 999** transitions), largest single configuration
**199** states (11), in under a second.  No cap is used to justify termination.
`--all --audit-labels` reports **73** emitted actions, no phantom anchor and no
unexercised mapping.

## Verdicts that changed against v3

| Case | v3 | v4 | Why |
|---|---|---|---|
| 37 | 40P01, no I2 | 40P01 + **I2** (deferral) | I2 at `returned`; M is still active at the abort |
| 40 | 40P01, no I2 | 40P01 + **I2** (deferral) | same; a shared key buys nothing |
| 38 | 40P01, no I2 | 40P01, no I2 | unchanged: the sweep commits the deletes before the call returns |
| 39 | holds (sensitivity) | holds (keyed; sweep pays) | same verdict; the only variant where the sweep itself pays |
| 42 | holds (vacuous I2(c)) | **I9** | the pair obligation sees the re-derived pair |
| 24 | I5 | **I5 + I9** | the slot is `None` and the sweep scanned anyway |
| 43 | I2 | **I2 + I9** | I2(c) plus the pair obligation |
| 10/11/12/13 | 163/219/163/163 | 147/199/147/147 | `returned` releases A's session keys at the call's return, not at `done`; verdicts unchanged |
| 53 | 64 | 60 | same release point; verdict unchanged |

## Answers required by the review

**(a) Is 37/40 an I2 deferral under `returned`?**  Yes.  At the state where A
has aborted and S has finished (`S:busy`, `40P01`), `returned=True` and
`done=False` because M is a different call still active.  Rows 20/21 are still
present, so I2(c) reports `I2-progress:20`/`I2-progress:21`.  That is exactly
the §8 item 3 deferral ("the dead rows stay for the next refused call"), not a
clean recovery.  If M's marker commits later, it pays the rows, but the refused
call's return state was already judged; if M's marker refuses or M aborts, the
done state still has rows 20/21 and I2.  38 is unchanged: the *sweep* commits
both rows before A's return, so the marker victim's debt is paid by S.

**(b) Does the plan need a `hide_path` key?**  Not under the plan as written.
The plan accepts a row-lock `Busy`/`40P01` from the sweep as a deferral (§8
item 3), so 37/40 are accepted I2-deferrals.  39's exclusive project key is the
only variant where the sweep itself pays (it serialises M behind the sweep, the
sweep commits before `returned`, and M starts afterwards with the rows gone).
The key is therefore a policy/behaviour choice, not an obligation: it is
required only if the plan is changed to insist on the call's own adoption at
every return with no deferral.  v3's "no key" conclusion was right, but its
premise ("M finishes the deletes") was wrong; v4 rests it on the accepted
deferral instead.

**(c) Is the slot's pair rule witnessed or an unverified obligation?**  On the
model's writer-reachable states it is **not witnessed**: the only row where the
named pair differs from a re-derived NULL pair is the synthetic
`branch-detached` op 23, and the detached-Branch lemma says no writer produces
one.  I9 makes the code-shape rule an explicit obligation and cases 24/42/43
show what a re-derivation does, but the lemma itself is an **unverified
obligation on the implementation**: `gc_intent` has no FK to `branch`, and the
model has no `branch` table.  The two §6.3 item 11 halves (named and unnamed
`delete_stack` shapes) are the tests that must assert the pair rule on a real
store.

## Exact dossier text to add (not applied here)

### 1. New §6.2.6 (insert after §6.2 item 5, before §6.3)

```markdown
### 6.2.6 The detached-Branch premise (§6.3 item 11)

`all_project.sql`'s branch arm is `project = $2 OR scope_id IN (SELECT
branch_id FROM branch WHERE layer_stack_id = $1)`.  The pair rule is
load-bearing only for a Branch-scope `gc_intent` whose `branch` row is gone
(the `project = $2` disjunct is the only one that reaches it).  No schema
constraint enforces the premise (`gc_intent` has no FK to `branch`); this
design relies on the following lemma:

**Lemma.** A `branch` row disappears only with (a) compaction's stack-wide row
delete: `delete_stack_batch` (`backend/postgresql/compact/cleanup.rs:445`,
branch `DELETE` `:511-512`) runs for every `dead_layer_stacks` entry at
`:729-731`, and the SQLite rebuild copies only the `kept_node` Branch rows into
the fresh file (`backend/sqlite/compact/build.rs:218-219`).  `remove_layerstack`
is not this path and has no shipped caller: its trait default is `Unsupported`
(`core/crates/layerfs-history/src/catalog/contract.rs:545`), its persistence
override (`history/catalog.rs:268`, which runs
`history/removal/branches.sql`) is called only by tests
(`tests/history/layerstack_removal.rs:111,119`), and `project.delete` only
writes the marker (`store-service/src/history/project_delete.rs:49-55`); or
(b) the GC prune `gc/unreachable_removal/branch.sql`, whose `kept_node` closure
retains a Branch that still has no own or stack marker
(`sql/postgresql/gc/kept_node_mark.sql:9-11`).  A Branch named by a live
Branch-scope intent has no own marker, so while its stack is live it is a
retained root and is not pruned; a Branch in a stack that carries a
`layer_stack_retired` marker is not a root either, and compaction is excluded
there by its Store-exclusive key, not by `kept_node`.  `delete_stack`'s
project-exclusive key (`lock_scope(2, stack, false)`,
`pg_try_advisory_xact_lock`, `gc/admission/intents.rs:733-745`) is
transaction-scoped and protects the marker only: it is released when that
transaction rolls back, before the failure-path sweep, whose own protection is
I9.

Consequently no writer-reachable store contains a Branch-scope intent whose
`branch` row is gone, and the slot's named pair and a re-derived NULL pair
agree on every writer-reachable row.  The pair rule still has to be asserted by
§6.3 item 11's two halves: the lemma is an assumption of this design, not a
proof from the schema.  If a future Branch-delete path or GC prune removes a
Branch named by a live intent, the sweep must be handed the slot's pair or the
affected intent is silently dropped.

**Model.** The explicit-state model v4 (`docs/issues/2.0-mine/formal/814/`)
states this lemma as an assumption (it has no `branch` table), keeps the
detached row synthetic, and adds obligation I9: the sweep's scan must be the
slot's pair, and must not run when the early `Retired`/`Absent` return left the
slot `None`.  Cases 24, 42 and 43 violate I9; 41 holds.  37/40 are the §8 item
3 I2 deferral under `returned`, not a clean recovery; the plan needs no
`hide_path` key unless it refuses that deferral.
```

### 2. Replace the `name_taken` sentence in §6.3 item 11

Current sentence to replace (in the `11/delete_stack_unnamed_sqlite`
paragraph):

> On this fixture both scans reach the two rows — they are Branch rows of the
> project's own Branch, so `ALL_PROJECT`'s branch subquery
> (`all_project.sql:6-13`) finds them with or without `$2`; a second stack with
> the same name is not constructible (`name_taken`,
> `history/graph/layerstack.rs:69-71`), so no writer-reachable row is visible
> through `project = $2` alone, and the two scans agree on every Store the
> writers can produce.

Exact replacement:

```markdown
On this fixture both scans reach the two rows — they are Branch rows of the
project's own Branch, so `ALL_PROJECT`'s branch subquery
(`all_project.sql:6-13`) finds them with or without `$2`.  The pair's `$2` is
load-bearing only for a Branch-scope intent whose `branch` row is gone; §6.2.6
states the lemma that no writer produces one (compaction's stack-wide delete,
not the test-only `remove_layerstack`; the GC prune's `kept_node` retains a
Branch named by a live intent only while the stack is live, and in a retired
stack compaction's Store-exclusive key, not `kept_node`, excludes it; the
project key is transaction-scoped and I9 protects the sweep).  `name_taken`
(`history/graph/layerstack.rs:69-71`) covers only cross-stack LayerStack-name
collisions and is not the argument for this premise.  The two scans therefore
agree on every writer-reachable Store; the model's detached row is synthetic,
and I9 checks the pair rule in code shape.
```

### 3. Replace the `## 形式模型` section (currently v2)

Current sentence: "本设计的显式状态模型 **v2** ..."  Replace the whole section
with:

```markdown
## 形式模型

本设计的显式状态模型 **v4**（`model.py` + `check.py`，BFS 去重、最短反例）在
`docs/issues/2.0-mine/formal/814/`。v3 取代 v2，v4 修正评审指出的三处
relabel：I2 改在调用返回态 `returned`（A aborted、S finished、REL）判定，
`done` 只用于活性；并发 marker 可在 settle 之后拒写或崩溃（`M:marker-refuse`
/ `M:abort`），不再假设 marker 替 victim 付款；新增 I9（sweep 的扫描必须
是 slot 的 pair），并由 §6.2.6 的 detached-Branch 引理支撑。59 个配置全部
匹配，37/40 记为 §8 item 3 接受的 I2 deferral，38 不变，39 是 keyed sweep
自行付款的唯一变体，42/24/43 由 I9 检查。动作到代码的映射见 `mapping.md`，
逐项修复见 `CHANGES-v4.md`。
```
