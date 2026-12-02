# I2 · 35_hide_path_epoch_tree

Tree: the post-`admit` epoch refusal rolls back both the marker and the adoption; I2(c) fails.

**Looked for:** I2. **Depth:** 6. **States explored:** 7. **Profile:** `tree`.

## Configuration

```
Config(name='35', scenario='hide_path_epoch', profile='tree', sqlite=True, sweep=False, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **6 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 4 | `A` | `A:marker` | `removal::admit marker writes` | shipped | A[settle->marker] |
| 5 | `A` | `A:marker-write` | `removal::remove_path paths::mark (path_removed)` | shipped | A[marker->epoch-fail stage+(('marker', 'A'), ('epoch', 'A'))] |
| 6 | `A` | `A:epoch-fail` | `removal::remove_path paths_advance_epoch = 0` | shipped (SQLite remove_path) | lock-op1@A; flags=('refused',); done=True; A[epoch-fail->done active->aborted stage+() refusal=Conflict(project epoch) error=Conflict(project epoch)] |

### Final state

| row | state |
|---|---|
| `1` | init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |

`done=True` `returned=True` `flags=('refused',)` `markers=()` `epochs=()`
A: status=`aborted` refusal=`Conflict(project epoch)` error=`Conflict(project epoch)` slot=`None` admit_ran=True
S: status=`idle` result=`None` released=`0`
deleted log: `()`

Obligations at this state: I2

## Proposed Rust test skeleton

```rust
#[test]
fn 35_hide_path_epoch_tree() {
    // Tree: the post-`admit` epoch refusal rolls back both the marker and the adoption; I2(c) fails.
    // model: python3 check.py --case 35_hide_path_epoch_tree
    // scenario: hide_path_epoch, plan=tree, sqlite=True
    // assertions follow the trace's final state and the violated obligation
}
```
