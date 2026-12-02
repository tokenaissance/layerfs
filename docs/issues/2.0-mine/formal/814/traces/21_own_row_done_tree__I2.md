# I2 · 21_own_row_done_tree

Tree: the no-row refusal still rolls back the adoption.

**Looked for:** I2. **Depth:** 5. **States explored:** 6. **Profile:** `tree`.

## Configuration

```
Config(name='21', scenario='own_done', profile='tree', sqlite=False, sweep=False, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **5 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('project', 'shared', 'A'),); lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 4 | `A` | `A:insert` | `register_in INSERT (insert.sql)` | shipped | A[settle->insert] |
| 5 | `A` | `A:no-row-refusal` | `insert.sql WHERE state <> 'done' returns no row` | shipped | keys=(); lane=None; lock-op1@A; flags=('refused',); done=True; A[insert->done active->aborted stage+() refusal=Conflict(gc intent op released as done) error=Conflict(gc intent op released as done)] |

### Final state

| row | state |
|---|---|
| `1` | init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |
| `2` | merge/done live=0 dead=0 unc=0 ev=NULL ms=250 v=1 |

`done=True` `returned=True` `flags=('refused',)` `markers=()` `epochs=()`
A: status=`aborted` refusal=`Conflict(gc intent op released as done)` error=`Conflict(gc intent op released as done)` slot=`None` admit_ran=True
S: status=`idle` result=`None` released=`0`
deleted log: `()`

Obligations at this state: I2

## Proposed Rust test skeleton

```rust
#[test]
fn 21_own_row_done_tree() {
    // Tree: the no-row refusal still rolls back the adoption.
    // model: python3 check.py --case 21_own_row_done_tree
    // scenario: own_done, plan=tree, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
