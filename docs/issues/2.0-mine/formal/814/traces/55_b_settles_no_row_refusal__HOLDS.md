# HOLDS · 55_b_settles_no_row_refusal

CHANGES-v3 item 4: a retained `done` row for B's own op -- `insert.sql`'s `WHERE state <> 'done'` returns no row (`B:no-row-refusal`).

**Looked for:** no violation. **Depth:** 10. **States explored:** 36. **Profile:** `plan`.

## Configuration

```
Config(name='55', scenario='b_settles', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=True, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **10 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('branch', 'shared', 'A'), ('project', 'shared', 'A')); A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:insert` | `register_in INSERT (insert.sql)` | shipped | A[settle->insert] |
| 4 | `A` | `A:insert-intent` | `register_in INSERT ... ON CONFLICT(op_id) DO UPDATE` | shipped | lock+op2@A; A[insert->commit stage+(('upsert', Row(op_id=2, kind='mount', scope='branch', state='live', uncertain=0, runtime='pid:7000@1@ns:7', boot='boot:1111:op:2', evidence=None, updated_ms=300, dead=False, live=True, heap=2, version=0)),)] |
| 5 | `A` | `A:commit` | `backend commit` | shipped | +gc_intent[2] mount/live live=1 dead=0 unc=0 ev=NULL ms=300 v=1; keys=(); lock-op2@A; flags=('admitted',); done=True; A[commit->done active->committed stage+()] |
| 6 | `B` | `B:begin` | `second session: register_separately` | shipped (second session) | keys=(('project', 'shared', 'B'),); lane=B; B[idle->scan idle->active] |
| 7 | `B` | `B:scan` | `intents::conflicts_for (second session)` | shipped | B[scan->settle] |
| 8 | `B` | `B:settle:5` | `intents::settle_dead -> release_in (second session)` | shipped | lock+op5@B; B[idx=1 stage+(('del_op', 5, None, 'B'),) judged+((5, 0),)] |
| 9 | `B` | `B:insert` | `INSERT ... ON CONFLICT(op_id) DO UPDATE (retry)` | shipped | B[settle->insert] |
| 10 | `B` | `B:no-row-refusal` | `insert.sql state <> 'done' no row (retry)` | shipped | keys=(); lane=None; lock-op5@B; flags=('admitted', 'b_refused'); B[insert->done active->aborted stage+()] |

### Final state

| row | state |
|---|---|
| `2` | mount/live live=1 dead=0 unc=0 ev=NULL ms=300 v=1 |
| `5` | init/live live=0 dead=1 unc=0 ev=text ms=100 v=0 |
| `6` | init/done live=0 dead=0 unc=0 ev=NULL ms=210 v=1 |

`done=True` `returned=False` `flags=('admitted', 'b_refused')` `markers=()` `epochs=()`
A: status=`committed` refusal=`None` error=`None` slot=`None` admit_ran=True
S: status=`idle` result=`None` released=`0`
deleted log: `()`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 55_b_settles_no_row_refusal() {
    // CHANGES-v3 item 4: a retained `done` row for B's own op -- `insert.sql`'s `WHERE state <> 'done'` returns no row (`B:no-row-refusal`).
    // model: python3 check.py --case 55_b_settles_no_row_refusal
    // scenario: b_settles, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
