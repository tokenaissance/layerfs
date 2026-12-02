# HOLDS · 20_own_row_done_plan

Requirement (iii)/finding 6: `insert.sql`'s `WHERE state <> 'done'` returns no row, so the registration refuses after settling; the sweep persists the adoption.

**Looked for:** no violation. **Depth:** 11. **States explored:** 12. **Profile:** `plan`.

## Configuration

```
Config(name='20', scenario='own_done', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **11 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('project', 'shared', 'A'),); lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 4 | `A` | `A:insert` | `register_in INSERT (insert.sql)` | shipped | A[settle->insert] |
| 5 | `A` | `A:no-row-refusal` | `insert.sql WHERE state <> 'done' returns no row` | shipped | lane=None; lock-op1@A; flags=('refused',); A[insert->done active->aborted stage+() refusal=Conflict(gc intent op released as done) error=Conflict(gc intent op released as done)] |
| 6 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->lock idle->active pair=slot] |
| 7 | `S` | `S:lock:1` | `SELECT ... FOR UPDATE ORDER BY op_id (row lock)` | design target (PG) | lock+op1@S; S[idx=1] |
| 8 | `S` | `S:judged` | `locking scan complete: judge the held rows` | design target | S[lock->judge] |
| 9 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete idx=0 judged+(Row(op_id=1, kind='init', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=100, dead=True, live=False, heap=1, version=0),)] |
| 10 | `S` | `S:release:1` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | S[idx=1 stage+(('del_op', 1, 0, 'S'),) released=1] |
| 11 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | -gc_intent[1] init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0; deleted+((1, 'S', 0, 0),); keys=(); lock-op1@S; flags=('refused', 'sweep_committed'); done=True; S[delete->done active->committed stage+() result=committed] |

### Final state

| row | state |
|---|---|
| `2` | merge/done live=0 dead=0 unc=0 ev=NULL ms=250 v=1 |

`done=True` `returned=True` `flags=('refused', 'sweep_committed')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`Conflict(gc intent op released as done)` error=`Conflict(gc intent op released as done)` slot=`None` admit_ran=True
S: status=`committed` result=`committed` released=`1`
deleted log: `((1, 'S', 0, 0),)`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 20_own_row_done_plan() {
    // Requirement (iii)/finding 6: `insert.sql`'s `WHERE state <> 'done'` returns no row, so the registration refuses after settling; the sweep persists the adoption.
    // model: python3 check.py --case 20_own_row_done_plan
    // scenario: own_done, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
