# I2 · 45_removal_registration_tree_pg

Tree on the same PostgreSQL shape: `register_in` adopted the dead row and its rollback discarded it. This is the PG-permanent #814 loss the marker path cannot show (its pre-scan refuses before any delete).

**Looked for:** I2. **Depth:** 6. **States explored:** 7. **Profile:** `tree`.

## Configuration

```
Config(name='45', scenario='removal_registration', profile='tree', sqlite=False, sweep=False, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **6 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:validate` | `intents::validate_scope: Branch-scope registration lookup` | design target (fix A) | keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A')); lane=A; A[idle->validate idle->active] |
| 2 | `A` | `A:validate-ok` | `intents::validate_scope passes: Branch and stack live` | design target (fix A) | A[validate->scan] |
| 3 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 4 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 5 | `A` | `A:keep:3` | `settle_dead kept set -> classify` | shipped | A[idx=2] |
| 6 | `A` | `A:refuse` | `classify + backend rollback` | shipped | keys=(); lane=None; lock-op1@A; flags=('refused',); done=True; A[settle->done active->aborted stage+() refusal=BusyOp error=BusyOp] |

### Final state

| row | state |
|---|---|
| `1` | init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |
| `3` | init/live live=1 dead=0 unc=0 ev=text ms=101 v=0 |

`done=True` `returned=True` `flags=('refused',)` `markers=()` `epochs=()`
A: status=`aborted` refusal=`BusyOp` error=`BusyOp` slot=`None` admit_ran=True
S: status=`idle` result=`None` released=`0`
deleted log: `()`

Obligations at this state: I2

## Proposed Rust test skeleton

```rust
#[test]
fn 45_removal_registration_tree_pg() {
    // Tree on the same PostgreSQL shape: `register_in` adopted the dead row and its rollback discarded it. This is the PG-permanent #814 loss the marker path cannot show (its pre-scan refuses before any delete).
    // model: python3 check.py --case 45_removal_registration_tree_pg
    // scenario: removal_registration, plan=tree, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
