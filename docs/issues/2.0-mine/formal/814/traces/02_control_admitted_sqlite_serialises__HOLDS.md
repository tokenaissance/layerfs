# HOLDS · 02_control_admitted_sqlite_serialises

Control: SQLite's single writer excludes the retry between scan and delete, so the same admitted call loses no live row.

**Looked for:** no violation. **Depth:** 6. **States explored:** 21. **Profile:** `tree`.

## Configuration

```
Config(name='02', scenario='admit_window', profile='tree', sqlite=True, sweep=False, guard='tuple_is', lock=True, retry='new_owner', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **6 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('branch', 'shared', 'A'), ('project', 'shared', 'A')); A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 4 | `A` | `A:insert` | `register_in INSERT (insert.sql)` | shipped | A[settle->insert] |
| 5 | `A` | `A:insert-intent` | `register_in INSERT ... ON CONFLICT(op_id) DO UPDATE` | shipped | lock+op2@A; A[insert->commit stage+(('upsert', Row(op_id=2, kind='mount', scope='branch', state='live', uncertain=0, runtime='pid:7000@1@ns:7', boot='boot:1111:op:2', evidence=None, updated_ms=300, dead=False, live=True, heap=2, version=0)),)] |
| 6 | `A` | `A:commit` | `backend commit` | shipped | -gc_intent[1] init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0; +gc_intent[2] mount/live live=1 dead=0 unc=0 ev=NULL ms=300 v=1; deleted+((1, 'A', None, 0),); keys=(); lock-op1@A,op2@A; flags=('admitted',); done=True; A[commit->done active->committed stage+()] |

### Final state

| row | state |
|---|---|
| `2` | mount/live live=1 dead=0 unc=0 ev=NULL ms=300 v=1 |

`done=True` `returned=False` `flags=('admitted',)` `markers=()` `epochs=()`
A: status=`committed` refusal=`None` error=`None` slot=`None` admit_ran=True
S: status=`idle` result=`None` released=`0`
deleted log: `((1, 'A', None, 0),)`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 02_control_admitted_sqlite_serialises() {
    // Control: SQLite's single writer excludes the retry between scan and delete, so the same admitted call loses no live row.
    // model: python3 check.py --case 02_control_admitted_sqlite_serialises
    // scenario: admit_window, plan=tree, sqlite=True
    // assertions follow the trace's final state and the violated obligation
}
```
