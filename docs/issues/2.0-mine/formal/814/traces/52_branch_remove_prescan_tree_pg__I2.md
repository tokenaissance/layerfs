# I2 · 52_branch_remove_prescan_tree_pg

The same passing pre-scan on the shipped tree: the marker write refuses after admit settled the dead row, the rollback discards it and no sweep exists -- the #814 loss on a pre-scan that did not refuse.

**Looked for:** I2. **Depth:** 9. **States explored:** 10. **Profile:** `tree`.

## Configuration

```
Config(name='52', scenario='branch_remove_prescan', profile='tree', sqlite=False, sweep=False, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **9 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A')); lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->prescan] |
| 3 | `A` | `A:prescan-pass` | `removal::admit PostgreSQL pre-scan (pass)` | shipped (PG) | A[prescan->settle] |
| 4 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 5 | `A` | `A:marker` | `removal::admit marker writes` | shipped | A[settle->marker] |
| 6 | `A` | `A:marker-write` | `removal::remove_path paths::mark (path_removed)` | shipped | A[marker->marker-fail stage+(('marker', 'A'), ('epoch', 'A'))] |
| 7 | `A` | `A:marker-refuse` | `mark_branch_removed/mark_stack_deleted: RETIRE_INSERT 0 -> Busy` | shipped (marker write refuses) | keys=(); lane=None; lock-op1@A; flags=('refused',); A[marker-fail->done active->aborted stage+() refusal=Busy error=Busy] |
| 8 | `REL` | `REL:release` | `gc_release of the call's own pre-registered intent` | shipped | lock+op2@REL; REL[idle->commit idle->active stage+(('del_own', 2),)] |
| 9 | `REL` | `REL:commit` | `backend commit (own release)` | shipped | -gc_intent[2] removal/live live=1 dead=0 unc=0 ev=NULL ms=300 v=0; lock-op2@REL; flags=('own_released', 'refused'); done=True; REL[commit->done active->committed stage+()] |

### Final state

| row | state |
|---|---|
| `1` | init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |

`done=True` `returned=True` `flags=('own_released', 'refused')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`Busy` error=`Busy` slot=`None` admit_ran=True
S: status=`idle` result=`None` released=`0`
deleted log: `()`

Obligations at this state: I2

## Proposed Rust test skeleton

```rust
#[test]
fn 52_branch_remove_prescan_tree_pg() {
    // The same passing pre-scan on the shipped tree: the marker write refuses after admit settled the dead row, the rollback discards it and no sweep exists -- the #814 loss on a pre-scan that did not refuse.
    // model: python3 check.py --case 52_branch_remove_prescan_tree_pg
    // scenario: branch_remove_prescan, plan=tree, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
